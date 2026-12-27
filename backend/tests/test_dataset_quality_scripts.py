from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from scripts.audit_duplicates import audit_dataset
from scripts.clean_dataset import build_quality_report


class DatasetQualityScriptTests(unittest.TestCase):
    def test_audit_detects_exact_copies_and_cross_split_video_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "image" / "real" / "real_033_frame_0001.jpg"
            copied = root / "train" / "real" / source.name
            source.parent.mkdir(parents=True)
            copied.parent.mkdir(parents=True)
            Image.new("RGB", (24, 24), (30, 40, 50)).save(source)
            copied.write_bytes(source.read_bytes())
            test_sample = root / "test" / "fake" / "fake_033_097_frame_0001.jpg"
            test_sample.parent.mkdir(parents=True)
            Image.new("RGB", (24, 24), (90, 80, 70)).save(test_sample)

            report = audit_dataset(root)

            self.assertEqual(report["exact_duplicate_group_count"], 1)
            self.assertEqual(report["source_identity_overlap_count"], 1)
            self.assertEqual(report["samples_without_recognized_group_identity_count"], 0)
            self.assertEqual(source.read_bytes(), copied.read_bytes())

    def test_quality_report_marks_corrupt_image_and_does_not_modify_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            corrupt = root / "train" / "fake" / "broken.jpg"
            corrupt.parent.mkdir(parents=True)
            corrupt.write_bytes(b"not an image")
            original = corrupt.read_bytes()

            report = build_quality_report(root)

            self.assertEqual(report["invalid_sample_count"], 1)
            self.assertEqual(report["quality_status"], "REVIEW_REQUIRED")
            self.assertEqual(corrupt.read_bytes(), original)

    def test_audio_group_metadata_is_retained_in_audit_rows(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            audio_dir = root / "audio" / "real"
            audio_dir.mkdir(parents=True)
            (audio_dir / "real_0001.wav").write_bytes(b"wave bytes")
            (root / "audio" / "metadata.json").write_text(json.dumps([{
                "filename": "real_0001.wav", "source": "dataset-x", "speaker_id": "speaker-1",
                "class": "real", "label": 0,
            }]), encoding="utf-8")

            report = audit_dataset(root)

            row = report["samples"][0]
            self.assertEqual(row["identity_group"], "dataset-x::speaker-1")


if __name__ == "__main__":
    unittest.main()
