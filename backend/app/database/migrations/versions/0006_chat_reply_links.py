"""Link streamed assistant turns to the user message that requested them."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "0006_chat_reply_links"
down_revision = "0005_chat_idempotency_consent"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {column["name"] for column in inspect(bind).get_columns("chat_messages")}
    if "reply_to_message_id" not in columns:
        op.add_column("chat_messages", sa.Column("reply_to_message_id", sa.String(length=36), nullable=True))
    indexes = {index["name"] for index in inspect(bind).get_indexes("chat_messages")}
    if "ix_chat_messages_reply_to_message_id" not in indexes:
        op.create_index("ix_chat_messages_reply_to_message_id", "chat_messages", ["reply_to_message_id"], unique=False)


def downgrade() -> None:
    # Keep conversation linkage metadata when application code is rolled back.
    pass
