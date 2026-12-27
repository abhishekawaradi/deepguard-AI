"""Persist chat idempotency and explicit external-provider consent."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "0005_chat_idempotency_consent"
down_revision = "0004_chat_conversations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {column["name"] for column in inspect(bind).get_columns("chat_messages")}
    if "client_message_id" not in columns:
        op.add_column("chat_messages", sa.Column("client_message_id", sa.String(length=36), nullable=True))
    if "provider_consent" not in columns:
        op.add_column("chat_messages", sa.Column("provider_consent", sa.Boolean(), nullable=False, server_default=sa.false()))
    indexes = {index["name"] for index in inspect(bind).get_indexes("chat_messages")}
    if "uq_chat_message_client_id" not in indexes:
        op.create_index(
            "uq_chat_message_client_id",
            "chat_messages",
            ["conversation_id", "client_message_id"],
            unique=True,
        )


def downgrade() -> None:
    # Conversation metadata is user data; keep the consent and idempotency audit trail.
    pass
