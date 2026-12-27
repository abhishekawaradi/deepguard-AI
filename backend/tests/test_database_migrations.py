from __future__ import annotations

import unittest
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import StaticPool

from backend.app.database.database import Base
import backend.app.database.models  # noqa: F401 - register model metadata


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def migrate(connection, revision="head") -> None:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "backend" / "app" / "database" / "migrations"))
    config.attributes["connection"] = connection
    command.upgrade(config, revision)


class DatabaseMigrationTests(unittest.TestCase):
    def make_engine(self):
        return create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            future=True,
        )

    def test_baseline_creates_a_new_schema(self):
        engine = self.make_engine()
        self.addCleanup(engine.dispose)
        with engine.begin() as connection:
            migrate(connection)
            tables = set(inspect(connection).get_table_names())
            self.assertIn("users", tables)
            self.assertIn("cases", tables)
            self.assertIn("case_members", tables)
            self.assertIn("chat_conversations", tables)
            self.assertIn("chat_messages", tables)
            self.assertIn("alembic_version", tables)

    def test_baseline_adds_new_tables_without_dropping_existing_rows(self):
        engine = self.make_engine()
        self.addCleanup(engine.dispose)
        with engine.begin() as connection:
            # Model this project's pre-archive schema explicitly. The baseline
            # must leave existing tables alone and revision 0003 must add the
            # archive column/index without losing the existing case row.
            connection.execute(text(
                "CREATE TABLE users ("
                "id VARCHAR(36) PRIMARY KEY, username VARCHAR(100) NOT NULL, "
                "email VARCHAR(255) NOT NULL, password_hash VARCHAR(255) NOT NULL, "
                "role VARCHAR(30) NOT NULL, is_active BOOLEAN NOT NULL, "
                "created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)"
            ))
            connection.execute(text(
                "CREATE TABLE cases ("
                "id VARCHAR(36) PRIMARY KEY, case_number VARCHAR(50) NOT NULL UNIQUE, "
                "title VARCHAR(255) NOT NULL, description TEXT, status VARCHAR(30) NOT NULL, "
                "priority VARCHAR(30) NOT NULL, owner_id VARCHAR(36) NOT NULL, "
                "created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)"
            ))
            connection.execute(text(
                "INSERT INTO users (id, username, email, password_hash, role, is_active, created_at, updated_at) "
                "VALUES ('legacy-user', 'legacy', 'legacy@example.test', 'hash', 'analyst', 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ))
            connection.execute(text(
                "INSERT INTO cases (id, case_number, title, status, priority, owner_id, created_at, updated_at) "
                "VALUES ('legacy-case', 'DG-LEGACY-1', 'Preserved case', 'OPEN', 'MEDIUM', 'legacy-user', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ))
            connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
            connection.execute(text("INSERT INTO alembic_version (version_num) VALUES ('0001_existing_schema_baseline')"))
            migrate(connection)
            self.assertEqual(connection.execute(text("SELECT title FROM cases WHERE id='legacy-case'")).scalar_one(), "Preserved case")
            self.assertIn("case_members", inspect(connection).get_table_names())
            self.assertEqual(connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one(), "0010_liveshield_sessions")
            self.assertIn("automation_jobs", inspect(connection).get_table_names())
            self.assertIn("finding_reviews", inspect(connection).get_table_names())
            self.assertIn("liveshield_sessions", inspect(connection).get_table_names())
            self.assertIn("liveshield_events", inspect(connection).get_table_names())
            columns = {column["name"] for column in inspect(connection).get_columns("cases")}
            self.assertIn("archived_at", columns)
            self.assertIn("ix_cases_archived_at", {index["name"] for index in inspect(connection).get_indexes("cases")})
            self.assertIn("chat_conversations", inspect(connection).get_table_names())
            self.assertIn("chat_messages", inspect(connection).get_table_names())
            message_columns = {column["name"] for column in inspect(connection).get_columns("chat_messages")}
            self.assertIn("client_message_id", message_columns)
            self.assertIn("reply_to_message_id", message_columns)
            self.assertIn("provider_consent", message_columns)

    def test_chat_history_upgrade_preserves_messages_and_adds_retry_consent_fields(self):
        engine = self.make_engine()
        self.addCleanup(engine.dispose)
        with engine.begin() as connection:
            migrate(connection, "0004_chat_conversations")
            # The legacy baseline uses today's model metadata for absent tables.
            # Recreate the original 0004 chat_messages shape to exercise both
            # additive chat upgrades against real pre-upgrade history.
            connection.execute(text("DROP TABLE chat_messages"))
            connection.execute(text(
                "CREATE TABLE chat_messages ("
                "id VARCHAR(36) PRIMARY KEY, conversation_id VARCHAR(36) NOT NULL, "
                "role VARCHAR(20) NOT NULL, content TEXT NOT NULL, status VARCHAR(20) NOT NULL, "
                "attachments_json TEXT NOT NULL, tool_calls_json TEXT NOT NULL, "
                "created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL, "
                "FOREIGN KEY(conversation_id) REFERENCES chat_conversations(id) ON DELETE CASCADE)"
            ))
            connection.execute(text(
                "CREATE INDEX ix_chat_messages_conversation_id ON chat_messages (conversation_id)"
            ))
            connection.execute(text(
                "INSERT INTO users (id, username, email, password_hash, role, is_active, created_at, updated_at) "
                "VALUES ('chat-legacy-user', 'legacy-chat', 'legacy-chat@example.test', 'hash', 'analyst', 1, "
                "'2026-10-13 10:00:00', '2026-10-13 10:00:00')"
            ))
            connection.execute(text(
                "INSERT INTO chat_conversations (id, owner_id, case_id, title, created_at, updated_at) "
                "VALUES ('chat-legacy-conversation', 'chat-legacy-user', NULL, 'Legacy chat', "
                "'2026-10-13 10:00:00', '2026-10-13 10:00:00')"
            ))
            connection.execute(text(
                "INSERT INTO chat_messages (id, conversation_id, role, content, status, attachments_json, "
                "tool_calls_json, created_at, updated_at) VALUES ('chat-legacy-message', 'chat-legacy-conversation', "
                "'user', 'Preserve this chat text.', 'complete', '[]', '[]', '2026-10-13 10:00:00', "
                "'2026-10-13 10:00:00')"
            ))
            migrate(connection)
            row = connection.execute(text(
                "SELECT content, client_message_id, provider_consent, reply_to_message_id FROM chat_messages "
                "WHERE id='chat-legacy-message'"
            )).one()
            self.assertEqual(row.content, "Preserve this chat text.")
            self.assertIsNone(row.client_message_id)
            self.assertFalse(row.provider_consent)
            self.assertIsNone(row.reply_to_message_id)
            self.assertEqual(
                connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one(),
                "0010_liveshield_sessions",
            )
            self.assertIn("assistant_memories", inspect(connection).get_table_names())
            self.assertIn("automation_jobs", inspect(connection).get_table_names())
            self.assertIn("finding_reviews", inspect(connection).get_table_names())
            self.assertIn("liveshield_sessions", inspect(connection).get_table_names())
            self.assertIn("liveshield_events", inspect(connection).get_table_names())


if __name__ == "__main__":
    unittest.main()
