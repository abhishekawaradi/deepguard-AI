"""Build a reproducible image split that keeps connected identities together.

This script never modifies the existing train/validation/test directories. The
output is marked license-unverified until an analyst records and reviews the
source terms in its dataset_manifest.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import shutil
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai_engine.dataset.split_validation import find_cross_split_source_overlap, source_video_ids

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
SPLIT_NAMES = ("train", "validation", "test")


class UnionFind:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, item: str) -> str:
        self.parent.setdefault(item, item)
        if self.parent[item] != item:
            self.parent[item] = self.find(self.parent[item])
        return self.parent[item]

    def union(self, left: str, right: str) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root != right_root:
            self.parent[max(left_root, right_root)] = min(left_root, right_root)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _collect(source_root: Path) -> tuple[list[tuple[Path, str, set[str]]], dict[str, set[str]]]:
    records: list[tuple[Path, str, set[str]]] = []
    union_find = UnionFind()
    for label in ("real", "fake"):
        class_dir = source_root / label
        if not class_dir.is_dir():
            raise FileNotFoundError(f"Expected class directory: {class_dir}")
        for path in sorted(item for item in class_dir.rglob("*") if item.is_file() and item.suffix.lower() in IMAGE_EXTENSIONS):
            identities = source_video_ids(path)
            if not identities:
                raise ValueError(f"Cannot derive source identity from filename: {path.name}")
            identity_list = sorted(identities)
            for identity in identity_list[1:]:
                union_find.union(identity_list[0], identity)
            for identity in identity_list:
                union_find.find(identity)
            records.append((path, label, identities))

    groups_by_identity: dict[str, set[str]] = {}
    for _path, _label, identities in records:
        for identity in identities:
            groups_by_identity.setdefault(union_find.find(identity), set()).add(identity)
    if not records:
        raise ValueError(f"No supported image files found under {source_root}")
    return records, groups_by_identity


def _assign_groups(group_roots: list[str], seed: int) -> dict[str, str]:
    if len(group_roots) < 6:
        raise ValueError(
            "At least six independent identity groups are required for a train/validation/test split."
        )
    shuffled = sorted(group_roots)
    random.Random(seed).shuffle(shuffled)
    train_count = max(1, int(len(shuffled) * 0.70))
    validation_count = max(1, int(len(shuffled) * 0.15))
    if train_count + validation_count >= len(shuffled):
        validation_count = 1
        train_count = len(shuffled) - 2
    split_groups = {
        "train": shuffled[:train_count],
        "validation": shuffled[train_count:train_count + validation_count],
        "test": shuffled[train_count + validation_count:],
    }
    return {group: split for split, groups in split_groups.items() for group in groups}


def build_split(source_root: Path, output_root: Path, seed: int = 42) -> dict:
    source_root = source_root.resolve()
    output_root = output_root.resolve()
    if output_root.exists():
        raise FileExistsError(
            f"Output already exists; choose a new destination to preserve prior data: {output_root}"
        )

    records, identity_groups = _collect(source_root)
    group_for_identity = {
        identity: group_root
        for group_root, identities in identity_groups.items()
        for identity in identities
    }
    group_splits = _assign_groups(list(identity_groups), seed)
    counts = {split: Counter() for split in SPLIT_NAMES}
    sample_rows = []

    output_root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="deepguard_split_", dir=output_root.parent) as temp_name:
        staging = Path(temp_name) / "dataset"
        for split in SPLIT_NAMES:
            for label in ("real", "fake"):
                (staging / split / label).mkdir(parents=True, exist_ok=True)

        sample_by_split: dict[str, list[Path]] = {split: [] for split in SPLIT_NAMES}
        for source_path, label, identities in records:
            component_roots = {group_for_identity[identity] for identity in identities}
            if len(component_roots) != 1:
                raise AssertionError(f"Identity component was not fully joined for {source_path.name}")
            component = next(iter(component_roots))
            split = group_splits[component]
            relative_source = source_path.relative_to(source_root / label)
            target = staging / split / label / relative_source
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                raise ValueError(f"Duplicate destination path in generated split: {target.relative_to(staging)}")
            shutil.copy2(source_path, target)
            sample_by_split[split].append(target)
            counts[split][label] += 1
            sample_rows.append({
                "path": target.relative_to(staging).as_posix(),
                "label": label,
                "source_ids": sorted(identities),
                "sha256": _sha256(source_path),
            })

        for split in SPLIT_NAMES:
            if not counts[split]["real"] or not counts[split]["fake"]:
                raise ValueError(f"Split {split!r} must contain both real and fake samples; found {counts[split]}")
        overlap = find_cross_split_source_overlap(sample_by_split)
        if overlap:
            raise AssertionError(f"Generated split still shares source IDs: {overlap}")

        manifest = {
            "dataset_id": f"deepguard-source-disjoint-{seed}",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "source_directory": source_root.name,
            "split_seed": seed,
            "split_group_count": len(identity_groups),
            "split_group_ids": {
                split: sorted(group for group, assigned in group_splits.items() if assigned == split)
                for split in SPLIT_NAMES
            },
            "sample_counts": {split: dict(counts[split]) for split in SPLIT_NAMES},
            "source_split_validation": "PASS",
            "license_status": "UNVERIFIED",
            "source_provenance_status": "NEEDS_REVIEW",
            "source_records": {
                "image_source": {
                    "dataset_family": "NOT_CONFIRMED",
                    "source_url_or_citation": "NOT_RECORDED",
                    "license_or_terms": "NOT_RECORDED",
                    "license_status": "UNVERIFIED",
                }
            },
            "warning": (
                "This generated split does not establish data rights or model validity. "
                "Record source, license/consent, collection terms, and source manifest before training or claims."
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
            # Windows/OneDrive can deny renaming a populated directory while
            # its parent TemporaryDirectory is under sync/antivirus scanning.
            # Fall back to a guarded copy into the new output path; never
            # overwrite a pre-existing candidate directory.
            output_root.mkdir(parents=True, exist_ok=False)
            try:
                shutil.copytree(staging, output_root, dirs_exist_ok=True)
            except Exception:
                shutil.rmtree(output_root, ignore_errors=True)
                raise
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=PROJECT_ROOT / "datasets" / "image")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "datasets" / "source_disjoint_candidate")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    manifest = build_split(args.source, args.output, args.seed)
    print(json.dumps({key: value for key, value in manifest.items() if key != "samples"}, indent=2))
    print(f"Manifest: {args.output.resolve() / 'dataset_manifest.json'}")


if __name__ == "__main__":
    main()
