"""Create a non-destructive dataset quality report and clean-sample manifest.

No source file is moved, renamed, rewritten, or deleted. Samples with unknown
lineage remain flagged; this script does not declare them safe to train on.
"""

from __future__ import annotations

import argparse
import json
import sys
import wave
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.audit_duplicates import audit_dataset


def _validate_file(path: Path, modality: str) -> tuple[str, str | None]:
    if path.stat().st_size == 0:
        return "INVALID", "EMPTY_FILE"
    try:
        if modality == "IMAGE":
            from PIL import Image
            with Image.open(path) as image:
                image.verify()
        elif modality == "AUDIO" and path.suffix.lower() == ".wav":
            with wave.open(str(path), "rb") as stream:
                if stream.getnframes() <= 0 or stream.getframerate() <= 0:
                    return "INVALID", "EMPTY_OR_INVALID_WAV_STREAM"
        elif modality in {"AUDIO", "VIDEO"}:
            return "NOT_VALIDATED", "DECODER_CHECK_NOT_CONFIGURED_FOR_THIS_FORMAT"
    except ImportError:
        return "NOT_VALIDATED", "OPTIONAL_VALIDATION_DEPENDENCY_UNAVAILABLE"
    except (OSError, ValueError, wave.Error) as exc:
        return "INVALID", f"DECODE_OR_HEADER_ERROR:{type(exc).__name__}"
    return "VALIDATED", None


def build_quality_report(root: Path) -> dict[str, Any]:
    root = root.resolve()
    audit = audit_dataset(root)
    rows = []
    issue_counts: Counter[str] = Counter()
    for sample in audit["samples"]:
        path = root / Path(sample["path"])
        status, issue = _validate_file(path, sample["modality"])
        if issue:
            issue_counts[issue.split(":", 1)[0]] += 1
        rows.append({
            "path": sample["path"],
            "modality": sample["modality"],
            "split": sample["split"],
            "class": sample["class"],
            "sha256": sample["sha256"],
            "validation": status,
            "issue": issue,
            "source_ids": sample["source_ids"],
            "identity_group": sample["identity_group"],
        })
    invalid = [row["path"] for row in rows if row["validation"] == "INVALID"]
    not_validated = [row["path"] for row in rows if row["validation"] == "NOT_VALIDATED"]
    clean = [row for row in rows if row["validation"] == "VALIDATED"]
    count_by_class: Counter[str] = Counter(
        f"{row['split'] or 'unsplit'}/{row['class'] or 'unlabeled'}" for row in rows
    )
    return {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset_root_name": root.name,
        "source_files_modified": False,
        "sample_count": len(rows),
        "class_counts_by_split": dict(sorted(count_by_class.items())),
        "validation_counts": dict(Counter(row["validation"] for row in rows)),
        "issue_counts": dict(sorted(issue_counts.items())),
        "invalid_sample_count": len(invalid),
        "not_fully_validated_sample_count": len(not_validated),
        "exact_duplicate_group_count": audit["exact_duplicate_group_count"],
        "near_duplicate_candidate_pair_count": len(audit["near_duplicate_image_pairs"]),
        "source_identity_split_overlap_count": audit["source_identity_overlap_count"],
        "samples_without_recognized_group_identity_count": audit["samples_without_recognized_group_identity_count"],
        "class_imbalance_note": "Counts are reported without resampling. Review each split's class counts before model evaluation.",
        "quality_status": "REVIEW_REQUIRED" if invalid or not_validated or audit["source_identity_overlap_count"] else "STRUCTURAL_CHECKS_PASSED_RIGHTS_UNVERIFIED",
        "rights_status": "UNVERIFIED",
        "limitations": [
            "Structural decoding does not establish that labels are correct or that a file has lawful training rights.",
            "Video media requires an explicitly configured decoder check; no decoded-video success is inferred here.",
            "Not-validated files are excluded from the clean-sample manifest, not deleted from disk.",
            "Near duplicates and source groups require human review before an evaluation split is accepted.",
        ],
        "invalid_samples": invalid,
        "not_fully_validated_samples": not_validated,
        "clean_manifest_candidates": clean,
        "audit": {key: audit[key] for key in (
            "exact_duplicate_groups", "near_duplicate_image_pairs", "source_identity_split_overlaps",
            "samples_without_recognized_group_identity",
        )},
        "samples": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=PROJECT_ROOT / "datasets")
    parser.add_argument("--report", type=Path, default=PROJECT_ROOT / "evaluation" / "results" / "dataset_quality_report.json")
    parser.add_argument("--manifest", type=Path, default=PROJECT_ROOT / "evaluation" / "results" / "clean_sample_manifest.json")
    args = parser.parse_args()
    report = build_quality_report(args.root)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    args.manifest.write_text(json.dumps({
        "schema_version": report["schema_version"],
        "generated_at": report["generated_at"],
        "rights_status": report["rights_status"],
        "warning": "Candidate file integrity only; not approved for training or evaluation until rights, labels, groups, and splits are reviewed.",
        "samples": report["clean_manifest_candidates"],
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in (
        "sample_count", "validation_counts", "issue_counts", "exact_duplicate_group_count",
        "near_duplicate_candidate_pair_count", "source_identity_split_overlap_count",
        "samples_without_recognized_group_identity_count", "quality_status", "rights_status",
    )}, indent=2))
    print(f"Quality report: {args.report.resolve()}")
    print(f"Candidate manifest: {args.manifest.resolve()}")


if __name__ == "__main__":
    main()
