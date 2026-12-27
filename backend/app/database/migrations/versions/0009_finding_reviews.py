"""Persist immutable examiner review history for stored AI findings."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "0009_finding_reviews"
down_revision = "0008_automation_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "finding_reviews" not in set(inspect(bind).get_table_names()):
        op.create_table(
            "finding_reviews",
            sa.Column("review_id", sa.String(length=36), nullable=False),
            sa.Column("case_id", sa.String(length=36), nullable=True),
            sa.Column("case_number_snapshot", sa.String(length=50), nullable=False),
            sa.Column("evidence_id", sa.String(length=40), nullable=False),
            sa.Column("analysis_id", sa.String(length=36), nullable=True),
            sa.Column("finding_id", sa.String(length=120), nullable=False),
            sa.Column("finding_sha256", sa.String(length=64), nullable=False),
            sa.Column("decision", sa.String(length=20), nullable=False),
            sa.Column("original_finding_json", sa.Text(), nullable=False),
            sa.Column("corrected_text", sa.Text(), nullable=True),
            sa.Column("rationale", sa.Text(), nullable=False),
            sa.Column("reviewer_user_id", sa.String(length=36), nullable=True),
            sa.Column("reviewer_username", sa.String(length=100), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("review_hash", sa.String(length=64), nullable=False),
            sa.ForeignKeyConstraint(["case_id"], ["cases.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["reviewer_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("review_id"),
        )
    indexes = {index["name"] for index in inspect(bind).get_indexes("finding_reviews")}
    for name, columns in (
        ("ix_finding_reviews_case_id", ["case_id"]),
        ("ix_finding_reviews_evidence_id", ["evidence_id"]),
        ("ix_finding_reviews_analysis_id", ["analysis_id"]),
        ("ix_finding_reviews_finding_id", ["finding_id"]),
        ("ix_finding_reviews_reviewer_user_id", ["reviewer_user_id"]),
        ("ix_finding_reviews_created_at", ["created_at"]),
        ("ix_finding_reviews_review_hash", ["review_hash"]),
    ):
        if name not in indexes:
            op.create_index(name, "finding_reviews", columns, unique=False)


def downgrade() -> None:
    # Review history is audit data; migrations never delete it automatically.
    pass
