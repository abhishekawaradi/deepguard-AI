"""Score only examiner-reviewed assistant grounding records; never invent labels."""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
REQUIRED_FIELDS = {
    "question", "expected_answer", "expected_evidence_references",
    "acceptable_uncertainty_response", "actual_assistant_answer",
    "retrieved_evidence_references", "cited_evidence_references", "review_status",
}


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def score_records(records: Iterable[dict[str, Any]]) -> dict[str, Any]:
    all_records = list(records)
    invalid_rows = [i for i, row in enumerate(all_records, start=1) if not REQUIRED_FIELDS.issubset(row)]
    reviewed = [row for row in all_records if row.get("review_status") == "reviewed"]
    evaluated = [row for row in reviewed if row.get("citation_correct") is not None]
    coverage_rows = [row for row in reviewed if row.get("evidence_covered") is not None]
    unsupported_rows = [row for row in reviewed if row.get("unsupported_claims_present") is not None]
    abstention_rows = [
        row for row in reviewed
        if isinstance(row.get("abstention_expected"), bool) and isinstance(row.get("abstention_observed"), bool)
    ]

    expected_total = retrieved_total = retrieved_relevant = 0
    for row in reviewed:
        expected = set(row.get("expected_evidence_references", []))
        retrieved = set(row.get("retrieved_evidence_references", []))
        expected_total += len(expected)
        retrieved_total += len(retrieved)
        retrieved_relevant += len(expected & retrieved)
    retrieval_precision_denominator = retrieved_total
    retrieval_recall_denominator = expected_total
    status = "READY" if reviewed and not invalid_rows else "INSUFFICIENT_REVIEWED_DATA"
    return {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "record_count": len(all_records),
        "reviewed_record_count": len(reviewed),
        "unreviewed_record_count": len(all_records) - len(reviewed),
        "invalid_record_rows": invalid_rows,
        "metrics": {
            "retrieval_precision": _ratio(retrieved_relevant, retrieval_precision_denominator),
            "retrieval_recall": _ratio(retrieved_relevant, retrieval_recall_denominator),
            "citation_correctness_rate": _ratio(sum(row["citation_correct"] is True for row in evaluated), len(evaluated)),
            "evidence_coverage_rate": _ratio(sum(row["evidence_covered"] is True for row in coverage_rows), len(coverage_rows)),
            "unsupported_claim_rate": _ratio(sum(row["unsupported_claims_present"] is True for row in unsupported_rows), len(unsupported_rows)),
            "uncertainty_handling_accuracy": _ratio(sum(row["abstention_expected"] == row["abstention_observed"] for row in abstention_rows), len(abstention_rows)),
        },
        "metric_denominators": {
            "retrieved_evidence_references": retrieval_precision_denominator,
            "expected_evidence_references": retrieval_recall_denominator,
            "citation_reviewed_records": len(evaluated),
            "coverage_reviewed_records": len(coverage_rows),
            "unsupported_claim_reviewed_records": len(unsupported_rows),
            "abstention_reviewed_records": len(abstention_rows),
        },
        "limitations": [
            "Metrics remain null when there are no examiner-reviewed examples for that measure.",
            "This evaluator does not establish reviewer agreement, representativeness, or scientific validity.",
            "Use case data only with appropriate consent and access controls; do not commit sensitive case text.",
        ],
    }


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    for line_number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON on line {line_number}.") from exc
        if not isinstance(row, dict):
            raise ValueError(f"Expected an object on line {line_number}.")
        rows.append(row)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=PROJECT_ROOT / "evaluation" / "assistant_grounding_review_set.jsonl")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "evaluation" / "results" / "assistant_grounding_metrics.json")
    args = parser.parse_args()
    report = score_records(load_jsonl(args.input))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"Report: {args.output.resolve()}")


if __name__ == "__main__":
    main()
