"""Persist LiveShield consent-attested sessions and hash-linked result events."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "0010_liveshield_sessions"
down_revision = "0009_finding_reviews"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(inspect(bind).get_table_names())
    if "liveshield_sessions" not in tables:
        op.create_table(
            "liveshield_sessions",
            sa.Column("session_id", sa.String(length=36), nullable=False),
            sa.Column("owner_id", sa.String(length=36), nullable=False),
            sa.Column("case_id", sa.String(length=36), nullable=True),
            sa.Column("capture_source", sa.String(length=32), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="ACTIVE"),
            sa.Column("audio_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("video_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("consent_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("model_versions_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
            sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["case_id"], ["cases.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("session_id"),
        )
    session_indexes = {index["name"] for index in inspect(bind).get_indexes("liveshield_sessions")}
    for name, columns in (
        ("ix_liveshield_sessions_owner_id", ["owner_id"]),
        ("ix_liveshield_sessions_case_id", ["case_id"]),
        ("ix_liveshield_sessions_status", ["status"]),
        ("ix_liveshield_sessions_started_at", ["started_at"]),
    ):
        if name not in session_indexes:
            op.create_index(name, "liveshield_sessions", columns, unique=False)

    tables = set(inspect(bind).get_table_names())
    if "liveshield_events" not in tables:
        op.create_table(
            "liveshield_events",
            sa.Column("event_id", sa.String(length=36), nullable=False),
            sa.Column("session_id", sa.String(length=36), nullable=False),
            sa.Column("sequence_no", sa.Integer(), nullable=False),
            sa.Column("event_type", sa.String(length=40), nullable=False),
            sa.Column("modality", sa.String(length=16), nullable=False),
            sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("payload_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("previous_event_hash", sa.String(length=64), nullable=True),
            sa.Column("event_hash", sa.String(length=64), nullable=False),
            sa.ForeignKeyConstraint(["session_id"], ["liveshield_sessions.session_id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("event_id"),
            sa.UniqueConstraint("session_id", "sequence_no", name="uq_liveshield_event_sequence"),
        )
    event_indexes = {index["name"] for index in inspect(bind).get_indexes("liveshield_events")}
    for name, columns in (
        ("ix_liveshield_events_session_id", ["session_id"]),
        ("ix_liveshield_events_occurred_at", ["occurred_at"]),
        ("ix_liveshield_events_event_hash", ["event_hash"]),
    ):
        if name not in event_indexes:
            op.create_index(name, "liveshield_events", columns, unique=False)


def downgrade() -> None:
    # Live session review records are audit data. Do not automatically drop them.
    pass
