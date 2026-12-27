"""Add owner-scoped assistant conversations and messages."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "0004_chat_conversations"
down_revision = "0003_case_archive"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(inspect(bind).get_table_names())
    if "chat_conversations" not in tables:
        op.create_table(
            "chat_conversations",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("owner_id", sa.String(length=36), nullable=False),
            sa.Column("case_id", sa.String(length=36), nullable=True),
            sa.Column("title", sa.String(length=160), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["case_id"], ["cases.id"]),
            sa.ForeignKeyConstraint(["owner_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
    indexes = {index["name"] for index in inspect(bind).get_indexes("chat_conversations")}
    if "ix_chat_conversations_owner_id" not in indexes:
        op.create_index("ix_chat_conversations_owner_id", "chat_conversations", ["owner_id"], unique=False)
    if "ix_chat_conversations_case_id" not in indexes:
        op.create_index("ix_chat_conversations_case_id", "chat_conversations", ["case_id"], unique=False)
    if "ix_chat_conversations_updated_at" not in indexes:
        op.create_index("ix_chat_conversations_updated_at", "chat_conversations", ["updated_at"], unique=False)

    tables = set(inspect(bind).get_table_names())
    if "chat_messages" not in tables:
        op.create_table(
            "chat_messages",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("conversation_id", sa.String(length=36), nullable=False),
            sa.Column("role", sa.String(length=20), nullable=False),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False),
            sa.Column("attachments_json", sa.Text(), nullable=False),
            sa.Column("tool_calls_json", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["conversation_id"], ["chat_conversations.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
    indexes = {index["name"] for index in inspect(bind).get_indexes("chat_messages")}
    if "ix_chat_messages_conversation_id" not in indexes:
        op.create_index("ix_chat_messages_conversation_id", "chat_messages", ["conversation_id"], unique=False)


def downgrade() -> None:
    # Assistant history is user data; keep it if application code is rolled back.
    pass
