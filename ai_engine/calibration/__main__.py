"""Run `python -m ai_engine.calibration {fit,evaluate} ...` locally."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from ai_engine.calibration.core import calibration_artifact_path
from ai_engine.calibration.workflow import evaluate_image_temperature, fit_image_temperature


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m ai_engine.calibration",
        description="Fit/evaluate image ResNet-18 temperature scaling from rights-reviewed manifests.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    fit = commands.add_parser("fit", help="Fit temperature on a dedicated calibration split and record the independent training split.")
    fit.add_argument("--dataset-root", type=Path, required=True)
    fit.add_argument("--training-manifest", type=Path, required=True)
    fit.add_argument("--calibration-manifest", type=Path, required=True)
    fit.add_argument("--model", type=Path, default=None)
    fit.add_argument("--output", type=Path, default=None)
    evaluate = commands.add_parser("evaluate", help="Evaluate pending temperature on a separate split.")
    evaluate.add_argument("--dataset-root", type=Path, required=True)
    evaluate.add_argument("--training-manifest", type=Path, required=True)
    evaluate.add_argument("--evaluation-manifest", type=Path, required=True)
    evaluate.add_argument("--model", type=Path, default=None)
    evaluate.add_argument("--artifact", type=Path, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "fit":
            result = fit_image_temperature(
                training_manifest_path=args.training_manifest,
                manifest_path=args.calibration_manifest,
                dataset_root=args.dataset_root,
                model_path=args.model,
                output_path=args.output or calibration_artifact_path(),
            )
        else:
            result = evaluate_image_temperature(
                training_manifest_path=args.training_manifest,
                manifest_path=args.evaluation_manifest,
                dataset_root=args.dataset_root,
                model_path=args.model,
                artifact_path=args.artifact or calibration_artifact_path(),
            )
        print(json.dumps(result, indent=2, allow_nan=False))
        return 0
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"Calibration {args.command} failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
