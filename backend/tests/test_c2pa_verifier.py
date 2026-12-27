from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from forensics.provenance.c2pa_verifier import MAX_REPORT_BYTES, verify_content_credentials


class C2PAVerifierTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.image = Path(self.tempdir.name) / "sample.jpg"
        self.image.write_bytes(b"not decoded by the wrapper")

    def test_missing_optional_validator_is_reported_without_claiming_no_manifest(self):
        with patch("forensics.provenance.c2pa_verifier._find_validator", return_value=None):
            report = verify_content_credentials(self.image)
        self.assertEqual(report["status"], "VALIDATOR_NOT_AVAILABLE")
        self.assertFalse(report["network_fetch_enabled"])
        self.assertEqual(report["trust_status"], "NOT_ASSESSED")

    def test_validator_uses_offline_settings_and_returns_only_bounded_findings(self):
        def fake_run(command, **kwargs):
            settings_path = Path(command[command.index("--settings") + 1])
            settings = settings_path.read_text(encoding="utf-8")
            self.assertIn("remote_manifest_fetch = false", settings)
            self.assertIn("ocsp_fetch = false", settings)
            self.assertNotIn("--info", command)
            kwargs["stdout"].write(json.dumps({
                "active_manifest": "test-manifest",
                "manifests": {"test-manifest": {}},
                "validation_status": [{"code": "claimSignature.mismatch", "url": "https://private.invalid"}],
            }).encode("utf-8"))
            return SimpleNamespace(returncode=0)

        with (
            patch("forensics.provenance.c2pa_verifier._find_validator", return_value="c2patool"),
            patch("forensics.provenance.c2pa_verifier.subprocess.run", side_effect=fake_run),
        ):
            report = verify_content_credentials(self.image)
        self.assertEqual(report["status"], "MANIFEST_PRESENT_WITH_VALIDATION_FINDINGS")
        self.assertEqual(report["manifest_count"], 1)
        self.assertEqual(report["validation_codes"], ["claimSignature.mismatch"])
        self.assertNotIn("private.invalid", json.dumps(report))
        self.assertEqual(report["trust_status"], "NOT_ASSESSED")

    def test_non_json_validator_output_is_not_returned_to_the_client(self):
        def fake_run(_command, **kwargs):
            kwargs["stdout"].write(b"traceback with /sensitive/local/path")
            return SimpleNamespace(returncode=2)

        with (
            patch("forensics.provenance.c2pa_verifier._find_validator", return_value="c2patool"),
            patch("forensics.provenance.c2pa_verifier.subprocess.run", side_effect=fake_run),
        ):
            report = verify_content_credentials(self.image)
        self.assertEqual(report["status"], "VALIDATOR_OUTPUT_INVALID")
        self.assertNotIn("sensitive", json.dumps(report))

    def test_oversized_validator_report_is_rejected(self):
        def fake_run(_command, **kwargs):
            kwargs["stdout"].write(b"x" * (MAX_REPORT_BYTES + 1))
            return SimpleNamespace(returncode=0)

        with (
            patch("forensics.provenance.c2pa_verifier._find_validator", return_value="c2patool"),
            patch("forensics.provenance.c2pa_verifier.subprocess.run", side_effect=fake_run),
        ):
            report = verify_content_credentials(self.image)
        self.assertEqual(report["status"], "VALIDATOR_OUTPUT_LIMIT_EXCEEDED")


if __name__ == "__main__":
    unittest.main()
