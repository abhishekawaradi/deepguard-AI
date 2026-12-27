from __future__ import annotations

import sys
import os
from pathlib import Path
from typing import Any

# ------------------------------------------------------------
# Make project root importable when this file is executed
# directly as: python evaluation/evaluate_image.py
# ------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


from ai_engine.dataset.split_validation import find_cross_split_source_overlap, source_video_ids
from ai_engine.models.deepfake_classifier import DeepfakeClassifier
from evaluation.benchmark import evaluate_predictions, save_json


DATASET_ROOT = Path(os.environ.get("DATASET_ROOT", PROJECT_ROOT / "datasets")).expanduser().resolve()
TEST_DIR = DATASET_ROOT / "test"

FAKE_DIR = TEST_DIR / "fake"
REAL_DIR = TEST_DIR / "real"

IMAGE_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
}


def collect_images(directory: Path) -> list[Path]:
    if not directory.exists():
        raise FileNotFoundError(
            f"Dataset directory not found: {directory}"
        )

    return sorted(
        path
        for path in directory.iterdir()
        if path.is_file()
        and path.suffix.lower() in IMAGE_EXTENSIONS
    )


def main() -> None:
    manifest_path = DATASET_ROOT / "dataset_manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError(
            "Evaluation is blocked because dataset_manifest.json is missing. "
            "Document the data source, license/consent, and split provenance first."
        )
    import json
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("license_status") != "VERIFIED" or manifest.get("source_provenance_status") != "VERIFIED":
        raise RuntimeError(
            "Evaluation is blocked until the dataset manifest verifies both license and source provenance."
        )
    split_paths = {
        split: [path for path in (DATASET_ROOT / split).rglob("*") if path.is_file()]
        for split in ("train", "validation", "test")
    }
    overlap = find_cross_split_source_overlap(split_paths)
    if overlap:
        raise RuntimeError(f"Evaluation is blocked because source identities cross splits: {list(overlap.items())[:8]}")

    fake_images = collect_images(FAKE_DIR)
    real_images = collect_images(REAL_DIR)

    print("========================================")
    print("DeepGuard AI - Image Model Evaluation")
    print("========================================")
    print(f"Fake test images : {len(fake_images)}")
    print(f"Real test images : {len(real_images)}")
    print(f"Total test images: {len(fake_images) + len(real_images)}")
    print()

    if not fake_images:
        raise RuntimeError(
            "No fake test images were found."
        )

    if not real_images:
        raise RuntimeError(
            "No real test images were found."
        )

    model_path = os.environ.get("DEEPGUARD_IMAGE_MODEL_PATH")
    classifier = DeepfakeClassifier(Path(model_path).expanduser() if model_path else None)

    print(f"Model status     : {classifier.model_status}")
    print(f"Device           : {classifier.device}")
    print(f"Image size       : {classifier.image_size}")
    print()

    if classifier.model is None:
        raise RuntimeError(
            f"Image model is not ready: "
            f"{classifier.model_status}"
        )

    y_true: list[int] = []
    y_pred: list[int] = []
    fake_probabilities: list[float] = []

    prediction_records: list[dict[str, Any]] = []

    all_samples = [
        (path, 1, "FAKE")
        for path in fake_images
    ] + [
        (path, 0, "REAL")
        for path in real_images
    ]

    for index, (image_path, true_label, true_name) in enumerate(
        all_samples,
        start=1,
    ):
        result = classifier.predict(image_path)

        if result.get("status") != "READY":
            raise RuntimeError(
                f"Inference failed for {image_path}: "
                f"{result}"
            )

        prediction_name = str(
            result["prediction"]
        ).upper()

        if prediction_name not in {"FAKE", "REAL"}:
            raise RuntimeError(
                f"Unexpected prediction for "
                f"{image_path.name}: "
                f"{prediction_name}"
            )

        predicted_label = (
            1 if prediction_name == "FAKE" else 0
        )

        fake_probability = float(
            result["fake_probability"]
        )

        y_true.append(true_label)
        y_pred.append(predicted_label)
        fake_probabilities.append(fake_probability)

        prediction_records.append({
            "filename": image_path.name,
            "source_ids": sorted(source_video_ids(image_path)),
            "true_label": true_name,
            "predicted_label": prediction_name,
            "fake_probability": round(
                fake_probability,
                6,
            ),
            "real_probability": round(
                float(result["real_probability"]),
                6,
            ),
        })

        print(
            f"[{index:03d}/{len(all_samples):03d}] "
            f"{image_path.name} | "
            f"actual={true_name} | "
            f"predicted={prediction_name} | "
            f"fake={fake_probability:.4f}"
        )

    report = evaluate_predictions(
        model_name="DeepGuard ResNet18 Image Deepfake Classifier",
        dataset="DeepGuard AI image test set",
        y_true=y_true,
        y_pred=y_pred,
        y_probability=fake_probabilities,
        sample_count=len(all_samples),
    )

    report["dataset_details"] = {
        "dataset_id": manifest.get("dataset_id", "NOT_REPORTED"),
        "dataset_root": str(DATASET_ROOT),
        "source_split_validation": "PASS",
        "license_status": manifest.get("license_status"),
        "source_provenance_status": manifest.get("source_provenance_status"),
        "test_source_group_count": len({
            source_id
            for path in (*fake_images, *real_images)
            for source_id in source_video_ids(path)
        }),
        "fake_samples": len(fake_images),
        "real_samples": len(real_images),
        "total_samples": len(all_samples),
    }

    report["model_details"] = {
        "architecture": "ResNet18",
        "checkpoint": str(classifier.model_path),
        "device": str(classifier.device),
        "image_size": classifier.image_size,
        "class_mapping": {
            "0": "REAL",
            "1": "FAKE",
        },
    }

    report["predictions"] = prediction_records

    output_path = save_json(
        report,
        "image_evaluation.json",
    )

    summary = {
        "model": report["model"],
        "dataset": report["dataset"],
        "sample_count": report["sample_count"],
        "metrics": report["metrics"],
        "confusion_matrix": report["confusion_matrix"],
        "roc_auc": (
            report["roc"]["roc_auc"]
            if report.get("roc")
            else None
        ),
        "calibrated": False,
    }

    save_json(
        summary,
        "metrics.json",
    )

    accuracy_summary = {
        "model": report["model"],
        "dataset": report["dataset"],
        "accuracy": report["metrics"]["accuracy"],
        "sample_count": report["sample_count"],
        "fake_samples": len(fake_images),
        "real_samples": len(real_images),
    }

    save_json(
        accuracy_summary,
        "accuracy.json",
    )

    print()
    print("========================================")
    print("IMAGE EVALUATION COMPLETE")
    print("========================================")
    print(
        f"Accuracy       : "
        f"{report['metrics']['accuracy']:.4f}"
    )
    print(
        f"Precision FAKE : "
        f"{report['metrics']['precision_fake']:.4f}"
    )
    print(
        f"Recall FAKE    : "
        f"{report['metrics']['recall_fake']:.4f}"
    )
    print(
        f"F1 FAKE        : "
        f"{report['metrics']['f1_fake']:.4f}"
    )
    print(
        f"ROC-AUC        : "
        f"{report['roc']['roc_auc']}"
    )
    print()
    print("Confusion Matrix:")
    print(
        report["confusion_matrix"]["matrix"]
    )
    print()
    print(f"Detailed report: {output_path}")


if __name__ == "__main__":
    main()
