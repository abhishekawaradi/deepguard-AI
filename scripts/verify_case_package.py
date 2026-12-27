"""Verify case-package member hashes and, when configured, an Ed25519 signature."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
import zipfile
from pathlib import Path, PurePosixPath

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


def _safe_member(name: str) -> None:
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "" in path.parts:
        raise ValueError(f"Unsafe archive member path: {name!r}")


def verify_package(archive_path: Path, public_key_path: Path | None = None) -> dict:
    with zipfile.ZipFile(archive_path, "r") as archive:
        manifest_bytes = archive.read("bundle_manifest.json")
        manifest = json.loads(manifest_bytes.decode("utf-8"))
        entries = manifest.get("entries")
        if not isinstance(entries, list):
            raise ValueError("Bundle manifest has no valid entries list.")
        names = set(archive.namelist())
        if len(names) != len(archive.namelist()):
            raise ValueError("Archive contains duplicate member names.")
        checked = 0
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
                raise ValueError("Bundle manifest contains an invalid entry.")
            member = entry["path"]
            _safe_member(member)
            if member not in names:
                raise ValueError(f"Manifest member is missing: {member}")
            content = archive.read(member)
            if len(content) != entry.get("size_bytes") or hashlib.sha256(content).hexdigest() != entry.get("sha256"):
                raise ValueError(f"Member integrity check failed: {member}")
            checked += 1

        signature_meta = manifest.get("signature") or {}
        signature_status = "UNSIGNED"
        if signature_meta.get("status") == "SIGNED":
            signature_name = signature_meta.get("detached_signature_path")
            if not isinstance(signature_name, str):
                raise ValueError("Signed manifest does not name its detached signature file.")
            _safe_member(signature_name)
            signature_record = json.loads(archive.read(signature_name).decode("utf-8"))
            if hashlib.sha256(manifest_bytes).hexdigest() != signature_record.get("manifest_sha256"):
                raise ValueError("Detached signature record does not match the manifest digest.")
            if public_key_path is None:
                signature_status = "TRUSTED_PUBLIC_KEY_REQUIRED"
            else:
                public_pem = public_key_path.read_bytes()
                public_key = serialization.load_pem_public_key(public_pem)
                if not isinstance(public_key, Ed25519PublicKey):
                    raise ValueError("Trusted public key must be Ed25519.")
                canonical_pem = public_key.public_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PublicFormat.SubjectPublicKeyInfo,
                )
                fingerprint = hashlib.sha256(canonical_pem).hexdigest()
                if fingerprint != signature_record.get("public_key_sha256") or fingerprint != signature_meta.get("public_key_sha256"):
                    raise ValueError("Trusted public-key fingerprint does not match the package.")
                signature = base64.b64decode(signature_record.get("signature_base64", ""), validate=True)
                try:
                    public_key.verify(signature, manifest_bytes)
                except InvalidSignature as exc:
                    raise ValueError("Ed25519 signature verification failed.") from exc
                signature_status = "VALID_TRUSTED_SIGNATURE"
        return {
            "status": "VERIFIED" if signature_status != "TRUSTED_PUBLIC_KEY_REQUIRED" else "HASHES_VERIFIED_SIGNATURE_UNVERIFIED",
            "entry_count_verified": checked,
            "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "signature_status": signature_status,
            "case_number": (manifest.get("case") or {}).get("case_number"),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--public-key", type=Path, help="Trusted Ed25519 public PEM distributed separately")
    args = parser.parse_args()
    result = verify_package(args.archive, args.public_key)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["signature_status"] == "TRUSTED_PUBLIC_KEY_REQUIRED":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
