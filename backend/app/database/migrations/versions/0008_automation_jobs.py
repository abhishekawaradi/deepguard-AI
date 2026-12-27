"""Add durable autonomous triage job persistence."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "0008_automation_jobs"
down_revision = "0007_assistant_memories"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "automation_jobs" not in set(inspect(bind).get_table_names()):
        op.create_table(
            "automation_jobs",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("owner_id", sa.String(length=36), nullable=False),
            sa.Column("case_id", sa.String(length=36), nullable=True),
            sa.Column("trigger_source", sa.String(length=40), nullable=False, server_default="manual_triage"),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="QUEUED"),
            sa.Column("current_stage", sa.String(length=80), nullable=False, server_default="Queued for autonomous triage"),
            sa.Column("progress_pct", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("input_summary_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("stages_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("ioc_graph_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("playbook_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("brief_markdown", sa.Text(), nullable=False, server_default=""),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.ForeignKeyConstraint(["case_id"], ["cases.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
    indexes = {index["name"] for index in inspect(bind).get_indexes("automation_jobs")}
    for name, cols in (
        ("ix_automation_jobs_owner_id", ["owner_id"]),
        ("ix_automation_jobs_case_id", ["case_id"]),
        ("ix_automation_jobs_status", ["status"]),
        ("ix_automation_jobs_created_at", ["created_at"]),
    ):
        if name not in indexes:
            op.create_index(name, "automation_jobs", cols, unique=False)


def downgrade() -> None:
    pass
