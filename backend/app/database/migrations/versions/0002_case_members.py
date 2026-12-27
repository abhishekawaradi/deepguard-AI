"""Add per-case analyst and reviewer membership."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "0002_case_members"
down_revision = "0001_existing_schema_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "case_members" in inspect(bind).get_table_names():
        return
    op.create_table(
        "case_members",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("case_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("permission", sa.String(length=20), nullable=False),
        sa.Column("added_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["added_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["case_id"], ["cases.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("case_id", "user_id", name="uq_case_member_user"),
    )
    op.create_index("ix_case_members_case_id", "case_members", ["case_id"], unique=False)
    op.create_index("ix_case_members_user_id", "case_members", ["user_id"], unique=False)


def downgrade() -> None:
    if "case_members" in inspect(op.get_bind()).get_table_names():
        op.drop_index("ix_case_members_user_id", table_name="case_members")
        op.drop_index("ix_case_members_case_id", table_name="case_members")
        op.drop_table("case_members")
