"""Add case archive state without removing forensic records."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "0003_case_archive"
down_revision = "0002_case_members"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {column["name"] for column in inspect(bind).get_columns("cases")}
    if "archived_at" not in columns:
        op.add_column("cases", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
    indexes = {index["name"] for index in inspect(bind).get_indexes("cases")}
    if "ix_cases_archived_at" not in indexes:
        op.create_index("ix_cases_archived_at", "cases", ["archived_at"], unique=False)


def downgrade() -> None:
    # Keep archive state when rolling back app code; dropping it would silently
    # restore archived investigations into the active register.
    pass
