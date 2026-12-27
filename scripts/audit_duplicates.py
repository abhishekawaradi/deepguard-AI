"""Audit dataset files for exact/near duplicates and source-group split leakage.

This script is read-only with respect to source data. It writes only its JSON
report. Perceptual hashes are candidate matches for human review, not proof that
two files share a source.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai_engine.dataset.split_validation import source_video_ids


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".flac", ".ogg"}
VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}
IGNORED_PARTS = {".git", "node_modules", "__pycache__", ".venv"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _modality(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in IMAGE_EXTENSIONS:
        return "IMAGE"
    if suffix in AUDIO_EXTENSIONS:
        return "AUDIO"
    if suffix in VIDEO_EXTENSIONS:
        return "VIDEO"
    return "OTHER"


def _split(path: Path) -> str | None:
    parts = {part.casefold() for part in path.parts}
    for split in ("train", "validation", "test"):
        if split in parts:
            return split
    return None


def _class(path: Path) -> str | None:
    for part in reversed(path.parts):
        folded = part.casefold()
        if folded == "original_sequences":
            return "real"
        if folded == "manipulated_sequences":
            return "fake"
        if folded in {"real", "fake", "genuine", "bonafide", "spoof"}:
            return {"genuine": "real", "bonafide": "real", "spoof": "fake"}.get(folded, folded)
    return None


def _source_ids(path: Path, modality: str) -> list[str]:
    ids = source_video_ids(path) if modality in {"IMAGE", "VIDEO"} else set()
    if not ids and modality == "VIDEO":
        match = re.fullmatch(r"(\d+)(?:_(\d+))?", path.stem)
        if match:
            ids = {item for item in match.groups() if item}
    return sorted(ids)


def _audio_metadata(root: Path) -> dict[str, dict[str, str]]:
    metadata = root / "audio" / "metadata.json"
    if not metadata.is_file():
        return {}
    try:
        rows = json.loads(metadata.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(rows, list):
        return {}
    result: dict[str, dict[str, str]] = {}
    for row in rows:
        if not isinstance(row, dict) or not row.get("filename"):
            continue
        source = str(row.get("source") or "").strip()
        speaker = str(row.get("speaker_id") or "").strip()
        result[Path(str(row["filename"])).name.casefold()] = {
            "identity_group": f"{source}::{speaker}" if source and speaker else "",
            "attack_id": str(row.get("attack_id") or "NOT_REPORTED"),
        }
    return result


def _difference_hash(path: Path) -> int | None:
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        with Image.open(path) as image:
            pixels = image.convert("L").resize((9, 8)).tobytes()
        bits = 0
        for row in range(8):
            base = row * 9
            for column in range(8):
                bits = (bits << 1) | int(pixels[base + column] > pixels[base + column + 1])
        return bits
    except (OSError, ValueError):
        return None


def audit_dataset(root: Path, *, near_threshold: int = 6) -> dict[str, Any]:
    root = root.resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Dataset root does not exist: {root}")
    audio_metadata = _audio_metadata(root)
    files = sorted(
        path for path in root.rglob("*")
        if path.is_file() and not (set(path.parts) & IGNORED_PARTS)
        and _modality(path) != "OTHER"
    )
    records: list[dict[str, Any]] = []
    exact_groups: dict[str, list[str]] = defaultdict(list)
    identity_splits: dict[str, set[str]] = defaultdict(set)
    class_counts: Counter[str] = Counter()
    split_class_counts: dict[str, Counter[str]] = defaultdict(Counter)
    image_hashes: list[tuple[str, int, set[str], str]] = []
    unknown_identity: list[str] = []

    for path in files:
        relative = path.relative_to(root).as_posix()
        modality = _modality(path)
        split = _split(path)
        label = _class(path)
        digest = sha256_file(path)
        source_ids = _source_ids(path, modality)
        metadata = audio_metadata.get(path.name.casefold(), {}) if modality == "AUDIO" else {}
        group = metadata.get("identity_group", "")
        groups = [f"video:{item}" for item in source_ids]
        if group:
            groups.append(f"speaker:{group}")
        if not groups:
            unknown_identity.append(relative)
        if split and label:
            class_counts[f"{split}/{label}"] += 1
            split_class_counts[split][label] += 1
        for identity in groups:
            if split:
                identity_splits[identity].add(split)
        exact_groups[digest].append(relative)
        records.append({
            "path": relative,
            "modality": modality,
            "split": split,
            "class": label,
            "size_bytes": path.stat().st_size,
            "sha256": digest,
            "source_ids": source_ids,
            "identity_group": group or None,
        })
        if modality == "IMAGE":
            value = _difference_hash(path)
            if value is not None:
                image_hashes.append((relative, value, set(source_ids), digest))

    exact_duplicates = [
        {"sha256": digest, "paths": sorted(paths)}
        for digest, paths in sorted(exact_groups.items()) if len(paths) > 1
    ]
    near_duplicates = []
    near_duplicate_count = 0
    for index, (left_path, left_hash, left_sources, left_digest) in enumerate(image_hashes):
        for right_path, right_hash, right_sources, right_digest in image_hashes[index + 1:]:
            if left_digest == right_digest or (left_sources and left_sources.intersection(right_sources)):
                continue
            distance = (left_hash ^ right_hash).bit_count()
            if 0 < distance <= near_threshold:
                near_duplicate_count += 1
                if len(near_duplicates) < 500:
                    near_duplicates.append({
                        "left": left_path,
                        "right": right_path,
                        "difference_hash_hamming_distance": distance,
                        "review_required": True,
                    })
    overlapping_groups = [
        {"identity_group": identity, "splits": sorted(splits)}
        for identity, splits in sorted(identity_splits.items()) if len(splits) > 1
    ]
    return {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset_root_name": root.name,
        "file_count": len(records),
        "class_counts_by_split": {split: dict(sorted(counts.items())) for split, counts in sorted(split_class_counts.items())},
        "exact_duplicate_groups": exact_duplicates,
        "exact_duplicate_group_count": len(exact_duplicates),
        "exact_duplicate_file_count": sum(len(paths) for paths in exact_groups.values() if len(paths) > 1),
        "near_duplicate_image_pairs": near_duplicates,
        "near_duplicate_candidate_pair_count": near_duplicate_count,
        "near_duplicate_examples_truncated": near_duplicate_count > len(near_duplicates),
        "near_duplicate_method": "64-bit difference hash on 9x8 grayscale thumbnails; candidate pairs only",
        "near_duplicate_hamming_threshold": near_threshold,
        "source_identity_split_overlaps": overlapping_groups,
        "source_identity_overlap_count": len(overlapping_groups),
        "samples_without_recognized_group_identity": unknown_identity,
        "samples_without_recognized_group_identity_count": len(unknown_identity),
        "limitations": [
            "A matching filename-derived source ID is a leakage warning, not proof of provenance.",
            "Unknown source IDs are not evidence of independence.",
            "Difference-hash similarity is a triage signal and requires human inspection.",
            "This audit does not verify dataset rights, consent, labels, or source lineage.",
        ],
        "samples": records,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=PROJECT_ROOT / "datasets")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "evaluation" / "results" / "duplicate_audit.json")
    parser.add_argument("--near-threshold", type=int, default=6)
    args = parser.parse_args()
    if not 0 <= args.near_threshold <= 64:
        parser.error("--near-threshold must be between 0 and 64")
    report = audit_dataset(args.root, near_threshold=args.near_threshold)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    bulky = {"samples", "exact_duplicate_groups", "near_duplicate_image_pairs", "source_identity_split_overlaps", "samples_without_recognized_group_identity"}
    summary = {key: value for key, value in report.items() if key not in bulky}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"Report: {args.output.resolve()}")


if __name__ == "__main__":
    main()
