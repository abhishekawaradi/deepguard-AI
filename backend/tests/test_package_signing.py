from __future__ import annotations

import base64
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from backend.app.services.package_signing import sign_manifest
from scripts.verify_case_package import verify_package


class PackageSigningTests(unittest.TestCase):
    def test_signed_package_requires_separately_supplied_trusted_public_key(self):
        key = Ed25519PrivateKey.generate()
        public_pem = key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        import hashlib
        fingerprint = hashlib.sha256(public_pem).hexdigest()
        member = b"case record"
        manifest = {
            "case": {"case_number": "DG-TEST-1"},
            "entries": [{"path": "case.json", "size_bytes": len(member), "sha256": hashlib.sha256(member).hexdigest()}],
            "signature": {"status": "SIGNED", "detached_signature_path": "bundle_signature.json", "public_key_sha256": fingerprint},
        }
        manifest_bytes = json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8")
        signature = sign_manifest(manifest_bytes, key, fingerprint)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive_path = root / "signed.zip"
            public_path = root / "trusted.pem"
            public_path.write_bytes(public_pem)
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("case.json", member)
                archive.writestr("bundle_manifest.json", manifest_bytes)
                archive.writestr("bundle_signature.json", json.dumps(signature))
            self.assertEqual(verify_package(archive_path)["signature_status"], "TRUSTED_PUBLIC_KEY_REQUIRED")
            verified = verify_package(archive_path, public_path)
            self.assertEqual(verified["signature_status"], "VALID_TRUSTED_SIGNATURE")
            self.assertEqual(verified["entry_count_verified"], 1)

    def test_modified_manifest_is_rejected(self):
        key = Ed25519PrivateKey.generate()
        public_pem = key.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            public_path = root / "trusted.pem"
            public_path.write_bytes(public_pem)
            manifest = {"case": {}, "entries": [], "signature": {"status": "SIGNED", "detached_signature_path": "bundle_signature.json", "public_key_sha256": "x"}}
            manifest_bytes = json.dumps(manifest).encode()
            signature = sign_manifest(manifest_bytes, key, "x")
            archive_path = root / "tampered.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("bundle_manifest.json", manifest_bytes + b" ")
                archive.writestr("bundle_signature.json", json.dumps(signature))
            with self.assertRaises(ValueError):
                verify_package(archive_path, public_path)


if __name__ == "__main__":
    unittest.main()
