"""Create reproducible group-disjoint candidate splits for existing datasets.

The image builder groups filename-linked source videos; the audio builder groups
dataset source and speaker. Both write new directories and leave source files
untouched. Candidate splits are not approved for training until rights are
verified by a responsible reviewer.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from evaluation.build_audio_source_disjoint_split import build_split as build_audio_split
from evaluation.build_source_disjoint_split import build_split as build_image_split


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--modality", choices=("image", "audio", "all"), default="all")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--image-source", type=Path, default=PROJECT_ROOT / "datasets" / "image")
    parser.add_argument("--image-output", type=Path, default=PROJECT_ROOT / "datasets" / "source_disjoint_candidate")
    parser.add_argument("--audio-source", type=Path, default=PROJECT_ROOT / "datasets" / "audio")
    parser.add_argument("--audio-output", type=Path, default=PROJECT_ROOT / "datasets" / "audio_source_disjoint_candidate")
    args = parser.parse_args()
    outputs = {}
    if args.modality in {"image", "all"}:
        outputs["image"] = build_image_split(args.image_source, args.image_output, args.seed)
    if args.modality in {"audio", "all"}:
        outputs["audio"] = build_audio_split(args.audio_source, args.audio_output, seed=args.seed)
    print(json.dumps({name: {
        "dataset_id": manifest.get("dataset_id"),
        "sample_counts": manifest.get("sample_counts"),
        "source_split_validation": manifest.get("source_split_validation"),
        "rights_status": manifest.get("license_status", "UNVERIFIED"),
        "manifest": str((args.image_output if name == "image" else args.audio_output) / "dataset_manifest.json"),
    } for name, manifest in outputs.items()}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
