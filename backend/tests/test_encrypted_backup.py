from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from scripts.backup_database import create_backup, restore_backup, verify_backup


class EncryptedBackupTests(unittest.TestCase):
    def test_backup_authenticates_and_restores_data_into_new_tree(self):
        key = bytes(range(32))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "source.db"
            with closing(sqlite3.connect(database)) as connection:
                connection.execute("CREATE TABLE sample (value TEXT)")
                connection.execute("INSERT INTO sample VALUES (?)", ("preserved",))
                connection.commit()
            evidence_root = root / "evidence"
            evidence_root.mkdir()
            original = evidence_root / "original.bin"
            original.write_bytes(b"original-evidence")
            archive = root / "case.dgbak"

            created = create_backup(
                archive,
                key,
                database_path=database,
                roots={"database/evidence_vault": evidence_root},
            )
            verified = verify_backup(archive, key)
            restored = restore_backup(archive, root / "restore", key)

            self.assertEqual(created["encryption"], "AES-256-GCM")
            self.assertEqual(verified["status"], "VERIFIED")
            self.assertEqual(restored["status"], "RESTORED_TO_EMPTY_DIRECTORY")
            self.assertEqual((root / "restore" / "database" / "evidence_vault" / "original.bin").read_bytes(), b"original-evidence")
            with closing(sqlite3.connect(root / "restore" / "database" / "deepguard.db")) as connection:
                self.assertEqual(connection.execute("SELECT value FROM sample").fetchone()[0], "preserved")

    def test_wrong_key_and_ciphertext_tampering_are_rejected(self):
        key = bytes(range(32))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "source.db"
            sqlite3.connect(database).close()
            archive = root / "case.dgbak"
            create_backup(archive, key, database_path=database, roots={})

            with self.assertRaisesRegex(ValueError, "authentication failed"):
                verify_backup(archive, bytes(reversed(range(32))))

            content = bytearray(archive.read_bytes())
            content[-20] ^= 0x01
            archive.write_bytes(content)
            with self.assertRaisesRegex(ValueError, "authentication failed"):
                verify_backup(archive, key)

    def test_restore_refuses_nonempty_destination(self):
        key = bytes(range(32))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "source.db"
            sqlite3.connect(database).close()
            archive = root / "case.dgbak"
            create_backup(archive, key, database_path=database, roots={})
            destination = root / "restore"
            destination.mkdir()
            sentinel = destination / "keep.txt"
            sentinel.write_text("do not overwrite", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "new or empty"):
                restore_backup(archive, destination, key)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "do not overwrite")


if __name__ == "__main__":
    unittest.main()
