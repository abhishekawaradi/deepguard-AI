"""Train the audio prototype only from a verified, speaker-disjoint manifest."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix

from ai_engine.audio.classifier import extract_classifier_features


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATASET_ROOT = Path(os.environ.get(
    "DEEPGUARD_AUDIO_DATASET_ROOT",
    PROJECT_ROOT / "datasets" / "audio_source_disjoint_candidate",
)).expanduser().resolve()
OUTPUT_DIR = Path(os.environ.get(
    "DEEPGUARD_AUDIO_MODEL_OUTPUT_DIR",
    PROJECT_ROOT / "output" / "models" / "audio",
)).expanduser().resolve()
MODEL_PATH = OUTPUT_DIR / "audio_deepfake_classifier.joblib"
METRICS_PATH = OUTPUT_DIR / "audio_classifier_metrics.json"
EXPECTED_SPLITS = ("train", "validation", "test")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_manifest_dataset(dataset_root: Path = DATASET_ROOT):
    manifest_path = dataset_root / "dataset_manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError("Training is blocked: dataset_manifest.json is missing.")
    manifest_bytes = manifest_path.read_bytes()
    try:
        manifest = json.loads(manifest_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Training is blocked: dataset_manifest.json is malformed.") from exc

    if manifest.get("license_status") != "VERIFIED":
        raise RuntimeError("Training is blocked until license_status=VERIFIED is supported by source records.")
    if manifest.get("source_provenance_status") != "VERIFIED":
        raise RuntimeError("Training is blocked until source_provenance_status=VERIFIED is recorded.")
    if manifest.get("source_split_validation") != "PASS":
        raise RuntimeError("Training is blocked because the manifest does not attest a passing split check.")
    source_records = manifest.get("source_records")
    if not isinstance(source_records, dict) or not source_records:
        raise RuntimeError("Training is blocked: manifest source records are missing.")
    if any(
        not isinstance(row, dict)
        or row.get("license_status") != "VERIFIED"
        or not row.get("source_url_or_citation")
        or row.get("source_url_or_citation") == "NOT_RECORDED"
        or not row.get("license_or_terms")
        or row.get("license_or_terms") == "NOT_RECORDED"
        for row in source_records.values()
    ):
        raise RuntimeError("Training is blocked: every dataset source needs a recorded citation and verified terms.")

    samples = manifest.get("samples")
    if not isinstance(samples, list) or not samples:
        raise RuntimeError("Training is blocked: manifest sample inventory is missing.")
    split_records = {split: [] for split in EXPECTED_SPLITS}
    seen_paths: set[str] = set()
    for row in samples:
        if not isinstance(row, dict):
            raise RuntimeError("Training is blocked: malformed sample entry in manifest.")
        relative = Path(str(row.get("path", "")))
        if relative.is_absolute() or ".." in relative.parts or len(relative.parts) < 3:
            raise RuntimeError("Training is blocked: unsafe sample path in manifest.")
        split, label = relative.parts[:2]
        if split not in split_records or label not in {"real", "fake"}:
            raise RuntimeError(f"Training is blocked: invalid split/class path {relative.as_posix()!r}.")
        normalized = relative.as_posix()
        if normalized in seen_paths:
            raise RuntimeError(f"Training is blocked: duplicate manifest path {normalized!r}.")
        seen_paths.add(normalized)
        path = (dataset_root / relative).resolve()
        try:
            path.relative_to(dataset_root.resolve())
        except ValueError as exc:
            raise RuntimeError("Training is blocked: sample path escaped dataset root.") from exc
        if not path.is_file() or _sha256(path) != row.get("sha256"):
            raise RuntimeError(f"Training is blocked: sample missing or hash mismatch for {normalized}.")
        if row.get("class") != label or row.get("label") != (1 if label == "fake" else 0):
            raise RuntimeError(f"Training is blocked: class label mismatch for {normalized}.")
        identity_group = row.get("identity_group")
        if not identity_group:
            raise RuntimeError(f"Training is blocked: identity group is missing for {normalized}.")
        split_records[split].append((path, int(row["label"]), str(identity_group), row))

    for split, rows in split_records.items():
        labels = {row[1] for row in rows}
        if labels != {0, 1}:
            raise RuntimeError(f"Training is blocked: {split} must contain both classes.")
    identity_splits: dict[str, set[str]] = {}
    for split, rows in split_records.items():
        for _path, _label, identity, _metadata in rows:
            identity_splits.setdefault(identity, set()).add(split)
    leakage = {identity: sorted(splits) for identity, splits in identity_splits.items() if len(splits) > 1}
    if leakage:
        raise RuntimeError(f"Training is blocked: speaker identities cross splits: {list(leakage.items())[:8]}")

    loaded = {}
    for split, rows in split_records.items():
        features, labels = [], []
        for path, label, _identity, _metadata in rows:
            features.append(extract_classifier_features(path))
            labels.append(label)
        loaded[split] = (np.asarray(features), np.asarray(labels), rows)
    return manifest, hashlib.sha256(manifest_bytes).hexdigest(), loaded


def main() -> None:
    print("DeepGuard AI — speaker-disjoint audio classifier training")
    manifest, manifest_sha256, dataset = load_manifest_dataset()
    x_train, y_train, train_rows = dataset["train"]
    x_validation, y_validation, validation_rows = dataset["validation"]
    x_test, y_test, test_rows = dataset["test"]

    model = RandomForestClassifier(
        n_estimators=300,
        max_depth=12,
        min_samples_leaf=2,
        class_weight="balanced",
        random_state=int(manifest.get("split_seed", 42)),
        n_jobs=-1,
    )
    model.fit(x_train, y_train)
    validation_accuracy = float(accuracy_score(y_validation, model.predict(x_validation)))
    predictions = model.predict(x_test)
    probabilities = model.predict_proba(x_test)[:, 1]
    test_accuracy = float(accuracy_score(y_test, predictions))

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, MODEL_PATH)
    metrics = {
        "model": "RandomForestClassifier",
        "feature_type": "MFCC + spectral features",
        "feature_dimension": int(x_train.shape[1]),
        "dataset_id": manifest.get("dataset_id"),
        "dataset_manifest_sha256": manifest_sha256,
        "split_validation": "PASS",
        "identity_group_field": manifest.get("identity_group_field"),
        "identity_group_counts": {
            split: len({row[2] for row in rows})
            for split, (_x, _y, rows) in dataset.items()
        },
        "sample_counts": {
            "train": int(len(y_train)),
            "validation": int(len(y_validation)),
            "test": int(len(y_test)),
        },
        "validation_accuracy": validation_accuracy,
        "test_accuracy": test_accuracy,
        "test_confusion_matrix": confusion_matrix(y_test, predictions, labels=[0, 1]).tolist(),
        "test_classification_report": classification_report(
            y_test, predictions, labels=[0, 1], target_names=["REAL", "FAKE"],
            output_dict=True, zero_division=0,
        ),
        "test_fake_probabilities": [float(value) for value in probabilities],
        "test_samples": [
            {
                "filename": row[0].name,
                "speaker_id": row[3].get("speaker_id"),
                "source": row[3].get("source"),
                "attack_id": row[3].get("attack_id"),
                "true_label": "FAKE" if row[1] else "REAL",
                "predicted_label": "FAKE" if int(prediction) else "REAL",
            }
            for row, prediction in zip(test_rows, predictions)
        ],
        "calibrated": False,
        "calibration_status": "NOT_CALIBRATED",
        "limitations": [
            "This evaluation holds out speaker identity groups, but not source families or attack IDs.",
            "A small selected corpus does not establish performance on field recordings or unseen codecs.",
            "Probabilities are raw classifier outputs and are not calibrated forensic confidence.",
        ],
    }
    METRICS_PATH.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    print(f"Training samples: {len(y_train)}; validation: {len(y_validation)}; test: {len(y_test)}")
    print(f"Validation accuracy: {validation_accuracy:.4f}")
    print(f"Held-out-speaker test accuracy: {test_accuracy:.4f}")
    print("Calibration: NOT_CALIBRATED")
    print(f"Model output: {MODEL_PATH}")
    print(f"Metrics: {METRICS_PATH}")


if __name__ == "__main__":
    main()
