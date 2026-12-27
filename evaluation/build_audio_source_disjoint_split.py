"""Build an audio training/evaluation candidate split grouped by source speaker.

The existing ``datasets/audio/metadata.json`` supplies speaker and attack IDs.
This script preserves the original audio folders and writes a new split with
file hashes. It deliberately leaves data-rights verification pending until the
dataset's actual terms are recorded in the generated manifest.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import shutil
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from sklearn.model_selection import GroupShuffleSplit


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SPLITS = ("train", "validation", "test")


def _digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def _split_records(records: list[dict], seed: int) -> dict[str, list[int]]:
    groups = [f"{row['source']}::{row['speaker_id']}" for row in records]
    labels = [int(row["label"]) for row in records]
    all_indices = list(range(len(records)))
    candidates: list[tuple[float, dict[str, list[int]]]] = []

    # GroupShuffleSplit provides the speaker-disjoint constraint. Try a fixed,
    # reproducible sequence and retain the closest class balance among valid
    # splits rather than accepting a split with a missing class.
    for attempt in range(1000):
        random_state = seed + attempt
        first = GroupShuffleSplit(n_splits=1, test_size=0.30, random_state=random_state)
        train_and_validation, test = next(first.split(all_indices, labels, groups))
        second = GroupShuffleSplit(n_splits=1, test_size=0.50, random_state=random_state + 10000)
        train_local, validation_local = next(second.split(
            train_and_validation,
            [labels[index] for index in train_and_validation],
            [groups[index] for index in train_and_validation],
        ))
        parts = {
            "train": [train_and_validation[index] for index in train_local],
            "validation": [train_and_validation[index] for index in validation_local],
            "test": list(test),
        }
        if any({labels[index] for index in indices} != {0, 1} for indices in parts.values()):
            continue

        total = len(records)
        expected = {"train": 0.70, "validation": 0.15, "test": 0.15}
        score = 0.0
        for split, indices in parts.items():
            score += ((len(indices) / total) - expected[split]) ** 2
            fake_ratio = sum(labels[index] for index in indices) / len(indices)
            score += 0.25 * (fake_ratio - 0.5) ** 2
        candidates.append((score, parts))

    if not candidates:
        raise ValueError("Could not form three speaker-disjoint splits containing both classes.")
    return min(candidates, key=lambda item: item[0])[1]


def build_split(audio_root: Path, output_root: Path, *, seed: int = 42) -> dict:
    audio_root = audio_root.resolve()
    output_root = output_root.resolve()
    metadata_path = audio_root / "metadata.json"
    if not metadata_path.is_file():
        raise FileNotFoundError(f"Speaker/source metadata is required: {metadata_path.name}")
    if output_root.exists():
        raise FileExistsError(f"Output already exists; choose a new location: {output_root}")

    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    if not isinstance(metadata, list) or not metadata:
        raise ValueError("Audio metadata must be a non-empty JSON list.")

    records: list[dict] = []
    seen: set[str] = set()
    for raw in metadata:
        if not isinstance(raw, dict):
            raise ValueError("Audio metadata rows must be objects.")
        filename = Path(str(raw.get("filename", ""))).name
        label = str(raw.get("class", "")).strip().lower()
        source = str(raw.get("source", "")).strip().lower()
        speaker_id = str(raw.get("speaker_id", "")).strip()
        if label not in {"real", "fake"} or not source or not speaker_id or not filename:
            raise ValueError(f"Incomplete source, speaker, or class metadata for {filename!r}.")
        if filename in seen:
            raise ValueError(f"Duplicate audio filename in metadata: {filename}")
        seen.add(filename)
        source_path = audio_root / label / filename
        if not source_path.is_file():
            raise FileNotFoundError(f"Metadata sample is missing: {label}/{filename}")
        records.append({
            "filename": filename,
            "class": label,
            "label": int(raw.get("label", 1 if label == "fake" else 0)),
            "source": source,
            "speaker_id": speaker_id,
            "attack_id": str(raw.get("attack_id") or "NOT_REPORTED"),
            "subset": str(raw.get("subset") or "NOT_REPORTED"),
            "source_file": source_path,
            "sha256": _digest(source_path),
        })
        if records[-1]["label"] != (1 if label == "fake" else 0):
            raise ValueError(f"Label/class mismatch for {filename}.")

    if len(records) != len(seen):
        raise ValueError("Audio metadata contains repeated samples.")
    parts = _split_records(records, seed)
    split_speakers = {
        split: sorted({f"{records[index]['source']}::{records[index]['speaker_id']}" for index in indices})
        for split, indices in parts.items()
    }
    for left_index, left in enumerate(SPLITS):
        for right in SPLITS[left_index + 1:]:
            overlap = set(split_speakers[left]) & set(split_speakers[right])
            if overlap:
                raise AssertionError(f"Speaker IDs cross {left}/{right}: {sorted(overlap)[:10]}")

    output_root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="deepguard_audio_split_", dir=output_root.parent) as temp:
        staging = Path(temp) / "dataset"
        sample_rows = []
        sample_counts = {split: Counter() for split in SPLITS}
        for split, indices in parts.items():
            for index in indices:
                row = records[index]
                relative_path = Path(split) / row["class"] / row["filename"]
                target = staging / relative_path
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(row["source_file"], target)
                sample_counts[split][row["class"]] += 1
                sample_rows.append({
                    "path": relative_path.as_posix(),
                    "class": row["class"],
                    "label": row["label"],
                    "source": row["source"],
                    "speaker_id": row["speaker_id"],
                    "identity_group": f"{row['source']}::{row['speaker_id']}",
                    "attack_id": row["attack_id"],
                    "source_subset": row["subset"],
                    "sha256": row["sha256"],
                })

        attack_splits: dict[str, set[str]] = {}
        for row in sample_rows:
            if row["class"] == "fake" and row["attack_id"] != "NOT_REPORTED":
                attack_splits.setdefault(row["attack_id"], set()).add(Path(row["path"]).parts[0])
        attack_overlap = sorted(key for key, values in attack_splits.items() if len(values) > 1)
        manifest = {
            "dataset_id": f"deepguard-audio-speaker-disjoint-{seed}",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "source_directory": audio_root.name,
            "source_metadata_file": metadata_path.name,
            "split_seed": seed,
            "split_strategy": "GroupShuffleSplit grouped by dataset source and speaker ID; 70/15/15 target",
            "identity_group_field": "source::speaker_id",
            "identity_group_count": len({f"{row['source']}::{row['speaker_id']}" for row in records}),
            "split_group_ids": split_speakers,
            "sample_counts": {split: dict(sample_counts[split]) for split in SPLITS},
            "source_split_validation": "PASS",
            "attack_ids_crossing_splits": attack_overlap,
            "license_status": "UNVERIFIED",
            "source_provenance_status": "PARTIAL",
            "source_records": {
                source: {
                    "dataset_family": source,
                    "source_url_or_citation": "NOT_RECORDED",
                    "license_or_terms": "NOT_RECORDED",
                    "license_status": "UNVERIFIED",
                }
                for source in sorted({row["source"] for row in records})
            },
            "warning": (
                "The bundled metadata contains speaker, source-family, subset, and attack identifiers. "
                "It does not contain the source URLs/citations or license/consent terms. Do not train or "
                "make performance claims until those records are verified. Speaker-disjoint evaluation "
                "does not hold attack methods or source families out."
            ),
            "samples": sorted(sample_rows, key=lambda row: row["path"]),
        }
        (staging / "dataset_manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        try:
            staging.replace(output_root)
        except OSError:
            # See the image builder: synced Windows folders may reject an
            # atomic directory rename even when the destination is new.
            output_root.mkdir(parents=True, exist_ok=False)
            try:
                shutil.copytree(staging, output_root, dirs_exist_ok=True)
            except Exception:
                shutil.rmtree(output_root, ignore_errors=True)
                raise
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=PROJECT_ROOT / "datasets" / "audio")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "datasets" / "audio_source_disjoint_candidate")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    manifest = build_split(args.source, args.output, seed=args.seed)
    print(json.dumps({key: value for key, value in manifest.items() if key != "samples"}, indent=2))
    print(f"Manifest: {args.output.resolve() / 'dataset_manifest.json'}")


if __name__ == "__main__":
    main()
