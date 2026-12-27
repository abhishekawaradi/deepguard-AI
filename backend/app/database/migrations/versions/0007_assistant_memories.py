"""Add private, user-approved personal assistant memories."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "0007_assistant_memories"
down_revision = "0006_chat_reply_links"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "assistant_memories" not in set(inspect(bind).get_table_names()):
        op.create_table(
            "assistant_memories",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("owner_id", sa.String(length=36), nullable=False),
            sa.Column("category", sa.String(length=24), nullable=False, server_default="preference"),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
    indexes = {index["name"] for index in inspect(bind).get_indexes("assistant_memories")}
    if "ix_assistant_memories_owner_id" not in indexes:
        op.create_index("ix_assistant_memories_owner_id", "assistant_memories", ["owner_id"], unique=False)


def downgrade() -> None:
    # Personal memory is user data; preserve it during application rollbacks.
    pass
