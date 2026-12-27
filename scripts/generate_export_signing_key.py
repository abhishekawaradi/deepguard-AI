"""Generate a case-export Ed25519 keypair outside the source tree."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def _outside_project(path: Path) -> Path:
    resolved = path.expanduser().resolve()
    try:
        resolved.relative_to(PROJECT_ROOT.resolve())
    except ValueError:
        return resolved
    raise ValueError("Signing keys must be stored outside the project directory.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-key", type=Path, required=True, help="Private PEM output path outside the project tree")
    parser.add_argument("--public-key", type=Path, required=True, help="Public PEM output path shared with trusted verifiers")
    args = parser.parse_args()
    try:
        private_path = _outside_project(args.private_key)
        public_path = _outside_project(args.public_key)
    except ValueError as exc:
        parser.error(str(exc))
    if private_path == public_path or private_path.exists() or public_path.exists():
        parser.error("Output paths must be different and must not already exist.")
    private_path.parent.mkdir(parents=True, exist_ok=True)
    public_path.parent.mkdir(parents=True, exist_ok=True)
    key = Ed25519PrivateKey.generate()
    private_bytes = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_bytes = key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    with private_path.open("xb") as private_file:
        private_file.write(private_bytes)
    try:
        with public_path.open("xb") as public_file:
            public_file.write(public_bytes)
    except Exception:
        private_path.unlink(missing_ok=True)
        raise
    try:
        os.chmod(private_path, 0o600)
    except OSError:
        pass
    print(f"Private key: {private_path}")
    print(f"Public key: {public_path}")
    print("Store the private key with restrictive operating-system ACLs. Distribute the public key fingerprint through a separate trusted channel.")


if __name__ == "__main__":
    main()
