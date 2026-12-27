"""Optional Ed25519 signatures for exported case-package manifests."""

from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


PROJECT_ROOT = Path(__file__).resolve().parents[3]
KEY_PATH_ENV = "DEEPGUARD_EXPORT_SIGNING_PRIVATE_KEY_PATH"


class PackageSigningError(RuntimeError):
    pass


def _public_key_pem(private_key: Ed25519PrivateKey) -> bytes:
    return private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def load_export_signing_key() -> tuple[Ed25519PrivateKey, str] | None:
    configured = os.getenv(KEY_PATH_ENV, "").strip()
    if not configured:
        return None
    key_path = Path(configured).expanduser().resolve()
    try:
        key_path.relative_to(PROJECT_ROOT.resolve())
    except ValueError:
        pass
    else:
        raise PackageSigningError("Export signing private keys must be stored outside the project directory.")
    try:
        key_bytes = key_path.read_bytes()
        key = serialization.load_pem_private_key(key_bytes, password=None)
    except (OSError, ValueError, TypeError) as exc:
        raise PackageSigningError("Configured export signing key is unavailable or invalid.") from exc
    if not isinstance(key, Ed25519PrivateKey):
        raise PackageSigningError("Configured export signing key must be an Ed25519 private key.")
    public_pem = _public_key_pem(key)
    return key, hashlib.sha256(public_pem).hexdigest()


def sign_manifest(manifest_bytes: bytes, key: Ed25519PrivateKey, fingerprint: str) -> dict[str, str]:
    return {
        "schema_version": "1.0",
        "algorithm": "Ed25519",
        "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "public_key_sha256": fingerprint,
        "signature_base64": base64.b64encode(key.sign(manifest_bytes)).decode("ascii"),
    }
