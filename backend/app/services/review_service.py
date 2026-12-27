"""Hash and serialization helpers for append-only examiner finding reviews."""

from __future__ import annotations

import hashlib
import json

from backend.app.database.models import FindingReview
from backend.app.services.evidence_service import canonical_json, utc_iso


def review_hash_payload(row: FindingReview) -> dict:
    return {
        "review_id": row.review_id,
        "case_id": row.case_id,
        "case_number_snapshot": row.case_number_snapshot,
        "evidence_id": row.evidence_id,
        "analysis_id": row.analysis_id,
        "finding_id": row.finding_id,
        "finding_sha256": row.finding_sha256,
        "decision": row.decision,
        "original_finding_json": row.original_finding_json,
        "corrected_text": row.corrected_text,
        "rationale": row.rationale,
        "reviewer_user_id": row.reviewer_user_id,
        "reviewer_username": row.reviewer_username,
        "created_at": utc_iso(row.created_at),
    }


def finding_review_hash(row: FindingReview) -> str:
    return hashlib.sha256(canonical_json(review_hash_payload(row)).encode("utf-8")).hexdigest()


def serialize_finding_review(row: FindingReview) -> dict:
    try:
        original = json.loads(row.original_finding_json)
    except json.JSONDecodeError:
        original = {"status": "MALFORMED_REVIEW_SNAPSHOT"}
    return {
        "review_id": row.review_id,
        "case_id": row.case_id,
        "case_number": row.case_number_snapshot,
        "evidence_id": row.evidence_id,
        "analysis_id": row.analysis_id,
        "finding_id": row.finding_id,
        "finding_sha256": row.finding_sha256,
        "decision": row.decision,
        "original_finding": original,
        "corrected_text": row.corrected_text,
        "rationale": row.rationale,
        "reviewer_user_id": row.reviewer_user_id,
        "reviewer_username": row.reviewer_username,
        "created_at": utc_iso(row.created_at),
        "review_hash": row.review_hash,
        "integrity_valid": finding_review_hash(row) == row.review_hash,
    }
