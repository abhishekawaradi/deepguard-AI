"""Create, verify, and restore authenticated encrypted local data backups.

The backup key must be supplied out of band through
DEEPGUARD_BACKUP_KEY_HEX as 64 hexadecimal characters (32 random bytes).
Restore writes only to a new empty directory and never overwrites live data.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import shutil
import sqlite3
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import BinaryIO, Iterable

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MAGIC = b"DGBK1"
NONCE_BYTES = 12
TAG_BYTES = 16
MANIFEST_NAME = "backup_manifest.json"
CHUNK_BYTES = 1024 * 1024


def _key_from_env() -> bytes:
    value = os.getenv("DEEPGUARD_BACKUP_KEY_HEX", "").strip()
    try:
        key = bytes.fromhex(value)
    except ValueError as exc:
        raise ValueError("DEEPGUARD_BACKUP_KEY_HEX must be 64 hexadecimal characters.") from exc
    if len(key) != 32:
        raise ValueError("DEEPGUARD_BACKUP_KEY_HEX must decode to exactly 32 bytes.")
    return key


def generate_backup_key() -> str:
    """Return a cryptographically random 256-bit key in hex form."""
    return secrets.token_hex(32)


class _EncryptingWriter:
    def __init__(self, destination: BinaryIO, key: bytes, nonce: bytes):
        self.destination = destination
        self.encryptor = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
        self.encryptor.authenticate_additional_data(MAGIC)

    def write(self, data: bytes) -> int:
        encrypted = self.encryptor.update(data)
        if encrypted:
            self.destination.write(encrypted)
        return len(data)

    def finish(self) -> None:
        final = self.encryptor.finalize()
        if final:
            self.destination.write(final)
        self.destination.write(self.encryptor.tag)

    def flush(self) -> None:
        self.destination.flush()


def _safe_name(name: str) -> None:
    path = PurePosixPath(name)
    if path.is_absolute() or not name or ".." in path.parts or "\\" in name or (path.parts and ":" in path.parts[0]):
        raise ValueError(f"Unsafe backup path: {name!r}")


def _sha256_file(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        while chunk := source.read(CHUNK_BYTES):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def _iter_root_files(roots: dict[str, Path]) -> Iterable[tuple[str, Path]]:
    for archive_root, root in roots.items():
        if not root.exists():
            continue
        if root.is_symlink() or not root.is_dir():
            raise ValueError(f"Backup root must be a real directory: {root}")
        for current, directories, files in os.walk(root, followlinks=False):
            current_path = Path(current)
            for directory in list(directories):
                candidate = current_path / directory
                if candidate.is_symlink():
                    raise ValueError(f"Symbolic links are not included in backups: {candidate}")
            for filename in files:
                source = current_path / filename
                if source.is_symlink() or not source.is_file():
                    raise ValueError(f"Only regular files can be backed up: {source}")
                relative = source.relative_to(root).as_posix()
                name = f"{archive_root}/{relative}" if relative else archive_root
                _safe_name(name)
                yield name, source


def _sqlite_snapshot(database_path: Path) -> bytes:
    if database_path.is_symlink() or not database_path.is_file():
        raise FileNotFoundError(f"SQLite database was not found: {database_path}")
    source = sqlite3.connect(str(database_path.resolve()), timeout=30)
    snapshot = sqlite3.connect(":memory:")
    try:
        source.backup(snapshot)
        return snapshot.serialize()
    finally:
        snapshot.close()
        source.close()


def _tar_add_bytes(archive: tarfile.TarFile, name: str, content: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(content)
    info.mode = 0o600
    info.mtime = int(datetime.now(timezone.utc).timestamp())
    import io
    archive.addfile(info, io.BytesIO(content))


def create_backup(
    output_path: Path,
    key: bytes,
    *,
    database_path: Path,
    roots: dict[str, Path],
) -> dict:
    if len(key) != 32:
        raise ValueError("Backup key must contain 32 bytes.")
    output_path = output_path.resolve()
    if output_path.exists():
        raise FileExistsError(f"Backup output already exists: {output_path}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    database_bytes = _sqlite_snapshot(database_path)
    sources = [("database/deepguard.db", database_bytes)]
    sources.extend(_iter_root_files(roots))
    names = [name for name, _ in sources]
    if len(names) != len(set(names)):
        raise ValueError("Backup inputs contain duplicate archive paths.")

    entries = []
    for name, source in sources:
        if isinstance(source, bytes):
            content_size = len(source)
            content_hash = hashlib.sha256(source).hexdigest()
        else:
            content_size, content_hash = _sha256_file(source)
        entries.append({"path": name, "size_bytes": content_size, "sha256": content_hash})
    manifest = {
        "schema_version": "1.0",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "encryption": "AES-256-GCM",
        "entries": entries,
    }
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")

    temporary_path = output_path.with_name(f".{output_path.name}.{secrets.token_hex(6)}.tmp")
    nonce = secrets.token_bytes(NONCE_BYTES)
    try:
        with temporary_path.open("xb") as raw:
            raw.write(MAGIC + nonce)
            encrypted = _EncryptingWriter(raw, key, nonce)
            with tarfile.open(fileobj=encrypted, mode="w|") as archive:
                for name, source in sources:
                    if isinstance(source, bytes):
                        _tar_add_bytes(archive, name, source)
                    else:
                        info = archive.gettarinfo(str(source), arcname=name)
                        info.uid = info.gid = 0
                        info.uname = info.gname = ""
                        with source.open("rb") as stream:
                            archive.addfile(info, stream)
                _tar_add_bytes(archive, MANIFEST_NAME, manifest_bytes)
            encrypted.finish()
            raw.flush()
            os.fsync(raw.fileno())
        os.replace(temporary_path, output_path)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise
    return {"backup_path": str(output_path), "entry_count": len(entries), "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(), "encryption": "AES-256-GCM"}


def _decrypt_to_temporary(archive_path: Path, key: bytes) -> BinaryIO:
    raw = archive_path.open("rb")
    try:
        header = raw.read(len(MAGIC) + NONCE_BYTES)
        if len(header) != len(MAGIC) + NONCE_BYTES or header[:len(MAGIC)] != MAGIC:
            raise ValueError("Not a supported DeepGuard encrypted backup.")
        nonce = header[len(MAGIC):]
        raw.seek(0, os.SEEK_END)
        encrypted_size = raw.tell() - len(header) - TAG_BYTES
        if encrypted_size < 0:
            raise ValueError("Backup is truncated.")
        raw.seek(len(header))
        raw_output = tempfile.TemporaryFile(mode="w+b")
        decryptor = Cipher(algorithms.AES(key), modes.GCM(nonce)).decryptor()
        decryptor.authenticate_additional_data(MAGIC)
        remaining = encrypted_size
        while remaining:
            chunk = raw.read(min(CHUNK_BYTES, remaining))
            if not chunk:
                raise ValueError("Backup ciphertext is truncated.")
            remaining -= len(chunk)
            raw_output.write(decryptor.update(chunk))
        tag = raw.read(TAG_BYTES)
        try:
            raw_output.write(decryptor.finalize_with_tag(tag))
        except InvalidTag as exc:
            raw_output.close()
            raise ValueError("Backup authentication failed: key is wrong or data was modified.") from exc
        raw_output.seek(0)
        return raw_output
    finally:
        raw.close()


def _verify_plain_tar(plain: BinaryIO) -> tuple[dict, list[tarfile.TarInfo]]:
    plain.seek(0)
    with tarfile.open(fileobj=plain, mode="r:") as archive:
        members = archive.getmembers()
        names = [member.name for member in members]
        if len(names) != len(set(names)):
            raise ValueError("Backup archive contains duplicate paths.")
        for member in members:
            _safe_name(member.name)
            if not member.isfile():
                raise ValueError("Backup contains a non-regular archive entry.")
        try:
            manifest_member = archive.getmember(MANIFEST_NAME)
            manifest_stream = archive.extractfile(manifest_member)
            if manifest_stream is None:
                raise ValueError("Backup manifest is unreadable.")
            manifest = json.loads(manifest_stream.read().decode("utf-8"))
        except (KeyError, json.JSONDecodeError) as exc:
            raise ValueError("Backup manifest is missing or invalid.") from exc
        entries = manifest.get("entries")
        if not isinstance(entries, list):
            raise ValueError("Backup manifest entries are invalid.")
        expected_names = {entry.get("path") for entry in entries if isinstance(entry, dict)}
        if len(expected_names) != len(entries) or expected_names | {MANIFEST_NAME} != set(names):
            raise ValueError("Backup entries do not match the manifest.")
        for entry in entries:
            name = entry.get("path")
            _safe_name(name)
            member = archive.getmember(name)
            stream = archive.extractfile(member)
            if stream is None:
                raise ValueError(f"Backup entry is unreadable: {name}")
            digest = hashlib.sha256()
            size = 0
            while chunk := stream.read(CHUNK_BYTES):
                digest.update(chunk)
                size += len(chunk)
            if size != entry.get("size_bytes") or digest.hexdigest() != entry.get("sha256"):
                raise ValueError(f"Backup entry integrity check failed: {name}")
        return manifest, members


def verify_backup(archive_path: Path, key: bytes) -> dict:
    plain = _decrypt_to_temporary(archive_path, key)
    try:
        manifest, _ = _verify_plain_tar(plain)
        return {"status": "VERIFIED", "entry_count": len(manifest["entries"]), "manifest": manifest}
    finally:
        plain.close()


def restore_backup(archive_path: Path, destination: Path, key: bytes) -> dict:
    plain = _decrypt_to_temporary(archive_path, key)
    try:
        manifest, members = _verify_plain_tar(plain)
        if destination.is_symlink():
            raise ValueError("Restore destination must not be a symbolic link.")
        destination = destination.resolve()
        if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
            raise ValueError("Restore destination must be a new or empty directory.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix="deepguard-restore-", dir=destination.parent))
        try:
            plain.seek(0)
            with tarfile.open(fileobj=plain, mode="r:") as archive:
                for member in members:
                    if member.name == MANIFEST_NAME:
                        continue
                    target = (staging / Path(*PurePosixPath(member.name).parts)).resolve()
                    if staging != target and staging not in target.parents:
                        raise ValueError("Backup path escapes restore destination.")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    source = archive.extractfile(member)
                    if source is None:
                        raise ValueError(f"Backup entry is unreadable: {member.name}")
                    with target.open("xb") as output:
                        while chunk := source.read(CHUNK_BYTES):
                            output.write(chunk)
            if destination.exists():
                destination.rmdir()
            os.replace(staging, destination)
        finally:
            if staging.exists():
                shutil.rmtree(staging)
        return {"status": "RESTORED_TO_EMPTY_DIRECTORY", "destination": str(destination), "entry_count": len(manifest["entries"])}
    finally:
        plain.close()


def _default_inputs() -> tuple[Path, dict[str, Path]]:
    from sqlalchemy.engine import make_url

    from backend.app.database.database import DATABASE_PATH, DATABASE_URL

    if make_url(DATABASE_URL).get_backend_name() != "sqlite":
        raise ValueError("This utility backs up SQLite only. Use the selected server database's native backup tooling.")

    return DATABASE_PATH, {
        "database/evidence_vault": PROJECT_ROOT / "database" / "evidence_vault",
        "storage": PROJECT_ROOT / "storage",
        "reports": PROJECT_ROOT / "reports",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("key", help="Print one random 256-bit backup key; store it outside this project.")
    create = commands.add_parser("create")
    create.add_argument("output", type=Path)
    verify = commands.add_parser("verify")
    verify.add_argument("archive", type=Path)
    restore = commands.add_parser("restore")
    restore.add_argument("archive", type=Path)
    restore.add_argument("destination", type=Path)
    args = parser.parse_args()
    if args.command == "key":
        print(generate_backup_key())
        return
    key = _key_from_env()
    if args.command == "create":
        database_path, roots = _default_inputs()
        result = create_backup(args.output, key, database_path=database_path, roots=roots)
    elif args.command == "verify":
        result = verify_backup(args.archive, key)
    else:
        result = restore_backup(args.archive, args.destination, key)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
