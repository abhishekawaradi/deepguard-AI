from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import torch
from PIL import Image

from ai_engine.calibration.core import (
    METHOD,
    MODEL_IDENTIFIER,
    compute_classification_metrics,
    data_sufficiency_issue,
    fit_temperature,
    inspect_calibration_artifact,
    temperature_scaled_probabilities,
)
from ai_engine.calibration.workflow import (
    ManifestError,
    _assert_disjoint_splits,
    evaluate_image_temperature,
    fit_image_temperature,
    load_dataset_manifest,
)
from ai_engine.models.deepfake_classifier import DeepfakeClassifier


class CalibrationCoreTests(unittest.TestCase):
    def test_temperature_scaling_fits_from_logits_and_metrics_are_finite(self):
        logits = [[5.0, -5.0], [-5.0, 5.0], [4.0, -4.0], [-4.0, 4.0]]
        labels = [0, 1, 0, 1]
        temperature = fit_temperature(logits, labels)
        self.assertTrue(0.05 <= temperature <= 20.0)
        before = compute_classification_metrics(logits, labels)
        after = compute_classification_metrics(logits, labels, temperature=temperature)
        self.assertEqual(before["sample_count"], 4)
        self.assertEqual(before["class_distribution"], {"fake": 2, "real": 2})
        self.assertEqual(before["roc_auc"], 1.0)
        self.assertEqual(len(after["reliability_diagram"]), 10)
        self.assertTrue(np.isfinite([after["nll"], after["brier_score"], after["ece"]]).all())
        self.assertEqual(temperature_scaled_probabilities(logits, temperature).shape, (4, 2))

    def test_metric_validation_handles_empty_missing_class_and_nonfinite_data(self):
        with self.assertRaises(ValueError):
            compute_classification_metrics([], [])
        with self.assertRaises(ValueError):
            fit_temperature([[1.0, 0.0], [0.0, 1.0]], [0, 0])
        with self.assertRaises(ValueError):
            compute_classification_metrics([[float("nan"), 0.0]], [0])
        with self.assertRaises(ValueError):
            compute_classification_metrics([[1.0, 0.0, -1.0]], [0])
        with self.assertRaises(ValueError):
            temperature_scaled_probabilities([[2.0, 1.0]], float("inf"))
        one_class = compute_classification_metrics([[2.0, 0.0], [1.0, 0.0]], [0, 0])
        self.assertIsNone(one_class["roc_auc"])
        self.assertEqual(one_class["class_distribution"]["real"], 0)

    def test_artifact_status_requires_compatibility_and_independent_metrics(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "image-calibration.json"
            base = inspect_calibration_artifact(
                checkpoint_hash="a" * 64,
                class_names=["fake", "real"],
                preprocessing="rgb-resize-224-imagenet-normalize-v1",
                artifact_path=path,
            )
            self.assertEqual(base["status"], "NOT_CONFIGURED")

            path.write_text("{bad json", encoding="utf-8")
            invalid = inspect_calibration_artifact(
                checkpoint_hash="a" * 64,
                class_names=["fake", "real"],
                preprocessing="rgb-resize-224-imagenet-normalize-v1",
                artifact_path=path,
            )
            self.assertEqual(invalid["status"], "INVALID_ARTIFACT")


class CalibrationManifestTests(unittest.TestCase):
    def setUp(self):
        self.signing_key_patch = patch.dict(os.environ, {"DEEPGUARD_CALIBRATION_SIGNING_KEY": "unit-test-only-private-key-0123456789abcdef"})
        self.signing_key_patch.start()
        self.addCleanup(self.signing_key_patch.stop)
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.root = Path(self.tempdir.name).resolve()
        self.training_records = []
        for index, (label, shade) in enumerate((("fake", 31), ("fake", 53), ("real", 201), ("real", 227))):
            image_path = self.root / f"training-{index}.png"
            Image.new("RGB", (8, 8), color=(shade, shade, shade)).save(image_path)
            self.training_records.append({"path": image_path.name, "label": label, "source_id": f"training-source-{index}"})
        self.training_manifest = self.write_manifest("training", self.training_records)
        self.records = []
        for index, (label, shade) in enumerate((("fake", 20), ("fake", 40), ("real", 210), ("real", 230))):
            image_path = self.root / f"sample-{index}.png"
            Image.new("RGB", (8, 8), color=(shade, shade, shade)).save(image_path)
            self.records.append({"path": image_path.name, "label": label, "source_id": f"source-{index}"})
        self.manifest = self.write_manifest("calibration", self.records)

    def write_manifest(self, split_id: str, records: list[dict], **overrides) -> Path:
        payload = {
            "dataset_id": "unit-test-synthetic-fixture",
            "split_id": split_id,
            "rights_status": "VERIFIED",
            "rights_reference": "Synthetic unit-test fixture only; not a project dataset or performance claim.",
            "rights_verified_by": "unit-test",
            "rights_verified_at": "2026-10-12",
            "records": records,
            **overrides,
        }
        path = self.root / f"{split_id}.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_manifest_loader_requires_labels_rights_source_ids_and_safe_paths(self):
        loaded = load_dataset_manifest(self.manifest, self.root, class_names=["fake", "real"])
        self.assertEqual(loaded["class_distribution"], {"fake": 2, "real": 2})
        self.assertEqual(loaded["sample_count"], 4)

        missing_rights = self.write_manifest("no-rights", self.records, rights_status="UNVERIFIED")
        with self.assertRaises(ManifestError):
            load_dataset_manifest(missing_rights, self.root, class_names=["fake", "real"])

        invalid_label = self.write_manifest("bad-label", [{**self.records[0], "label": "unknown"}, *self.records[1:]])
        with self.assertRaises(ManifestError):
            load_dataset_manifest(invalid_label, self.root, class_names=["fake", "real"])

        traversal = self.write_manifest("traversal", [{**self.records[0], "path": "../outside.png"}, *self.records[1:]])
        with self.assertRaises(ManifestError):
            load_dataset_manifest(traversal, self.root, class_names=["fake", "real"])

        duplicate = self.write_manifest("duplicate", [*self.records[:3], {**self.records[3], "path": self.records[2]["path"]}])
        with self.assertRaises(ManifestError):
            load_dataset_manifest(duplicate, self.root, class_names=["fake", "real"])

    def test_project_calibration_floor_checks_samples_and_distinct_source_groups(self):
        summary = load_dataset_manifest(self.manifest, self.root, class_names=["fake", "real"])
        issue = data_sufficiency_issue(summary, split_name="Calibration")
        self.assertIn("at least 50 samples", issue)
        self.assertIn("10 distinct source groups", issue)

        too_few_groups = {
            **summary,
            "sample_sha256": [
                {**row, "source_id": f"one-{row['label']}"}
                for row in summary["sample_sha256"]
            ],
        }
        self.assertIsNotNone(data_sufficiency_issue(
            too_few_groups,
            split_name="Calibration",
            minimum_samples_per_class=2,
            minimum_source_groups_per_class=2,
        ))

    def test_fit_saves_pending_artifact_then_independent_evaluation_completes_it(self):
        evaluation_records = []
        for index, (label, shade) in enumerate((("fake", 25), ("fake", 50), ("real", 205), ("real", 235))):
            image_path = self.root / f"eval-{index}.png"
            Image.new("RGB", (8, 8), color=(shade, shade, shade)).save(image_path)
            evaluation_records.append({"path": image_path.name, "label": label, "source_id": f"eval-source-{index}"})
        evaluation_manifest = self.write_manifest("evaluation", evaluation_records)

        class FakeClassifier:
            model = object()
            model_status = "READY"
            class_names = ["fake", "real"]
            model_name = "SyntheticTestModel"
            model_version = "UNIT_TEST_ONLY"
            model_identifier = MODEL_IDENTIFIER
            checkpoint_sha256 = "b" * 64
            preprocessing_version = "rgb-resize-224-imagenet-normalize-v1"

            def __init__(self, artifact_path):
                self.calibration_path = Path(artifact_path)

            def predict_logits(self, path: Path):
                with Image.open(path) as image:
                    pixel = image.convert("RGB").getpixel((0, 0))[0]
                return [4.0, -4.0] if pixel < 128 else [-4.0, 4.0]

        artifact_path = self.root / "temperature.json"
        fake_classifier = FakeClassifier(self.root / "temperature.json")
        with patch("ai_engine.calibration.workflow._new_classifier", return_value=fake_classifier):
            with self.assertRaisesRegex(ManifestError, "at least 50 samples"):
                fit_image_temperature(
                    training_manifest_path=self.training_manifest,
                    manifest_path=self.manifest,
                    dataset_root=self.root,
                    output_path=artifact_path,
                )
            self.assertFalse(artifact_path.exists())

            for target, value in (
                ("ai_engine.calibration.core.MIN_CALIBRATION_SAMPLES_PER_CLASS", 2),
                ("ai_engine.calibration.core.MIN_CALIBRATION_SOURCE_GROUPS_PER_CLASS", 2),
            ):
                context = patch(target, value)
                context.start()
                self.addCleanup(context.stop)

            fitted = fit_image_temperature(
                training_manifest_path=self.training_manifest,
                manifest_path=self.manifest,
                dataset_root=self.root,
                output_path=artifact_path,
            )
            self.assertEqual(fitted["status"], "INSUFFICIENT_DATA")
            pending = inspect_calibration_artifact(
                checkpoint_hash=fake_classifier.checkpoint_sha256,
                class_names=fake_classifier.class_names,
                preprocessing=fake_classifier.preprocessing_version,
                model_identifier=MODEL_IDENTIFIER,
                model_version=fake_classifier.model_version,
                artifact_path=artifact_path,
            )
            self.assertEqual(pending["status"], "INSUFFICIENT_DATA")
            self.assertFalse(pending["evaluation_complete"])
            deferred = evaluate_image_temperature(
                training_manifest_path=self.training_manifest,
                manifest_path=evaluation_manifest,
                dataset_root=self.root,
                artifact_path=artifact_path,
            )
            self.assertEqual(deferred["status"], "INSUFFICIENT_DATA")
            self.assertIn("Evaluation split is below the project evidence floor", deferred["reason"])
            pending_after_small_eval = inspect_calibration_artifact(
                checkpoint_hash=fake_classifier.checkpoint_sha256,
                class_names=fake_classifier.class_names,
                preprocessing=fake_classifier.preprocessing_version,
                model_identifier=MODEL_IDENTIFIER,
                model_version=fake_classifier.model_version,
                artifact_path=artifact_path,
            )
            self.assertEqual(pending_after_small_eval["status"], "INSUFFICIENT_DATA")
            self.assertIn("Evaluation split is below the project evidence floor", pending_after_small_eval["reason"])

            mismatched = inspect_calibration_artifact(
                checkpoint_hash="d" * 64,
                class_names=fake_classifier.class_names,
                preprocessing=fake_classifier.preprocessing_version,
                model_identifier=MODEL_IDENTIFIER,
                model_version=fake_classifier.model_version,
                artifact_path=artifact_path,
            )
            self.assertEqual(mismatched["status"], "MODEL_MISMATCH")
            self.assertFalse(mismatched["artifact_compatible"])

            for target in (
                "ai_engine.calibration.core.MIN_EVALUATION_SAMPLES_PER_CLASS",
                "ai_engine.calibration.core.MIN_EVALUATION_SOURCE_GROUPS_PER_CLASS",
            ):
                context = patch(target, 2)
                context.start()
                self.addCleanup(context.stop)
            evaluated = evaluate_image_temperature(
                training_manifest_path=self.training_manifest,
                manifest_path=evaluation_manifest,
                dataset_root=self.root,
                artifact_path=artifact_path,
            )

        self.assertEqual(evaluated["status"], "CALIBRATED")
        self.assertEqual(evaluated["evaluation"]["sample_count"], 4)
        final_status = inspect_calibration_artifact(
            checkpoint_hash=fake_classifier.checkpoint_sha256,
            class_names=fake_classifier.class_names,
            preprocessing=fake_classifier.preprocessing_version,
            model_identifier=MODEL_IDENTIFIER,
            model_version=fake_classifier.model_version,
            artifact_path=artifact_path,
        )
        self.assertEqual(final_status["status"], "CALIBRATED")
        self.assertTrue(final_status["artifact_compatible"])
        self.assertTrue(final_status["evaluation_complete"])
        self.assertEqual(final_status["fit_metrics"]["raw"]["sample_count"], 4)
        self.assertEqual(final_status["metrics"]["raw"]["sample_count"], 4)

        calibration_data = load_dataset_manifest(self.manifest, self.root, class_names=["fake", "real"])
        overlapping = self.write_manifest("overlapping", [{**evaluation_records[0], "source_id": self.records[0]["source_id"]}, *evaluation_records[1:]])
        overlapping_data = load_dataset_manifest(overlapping, self.root, class_names=["fake", "real"])
        with self.assertRaises(ManifestError):
            _assert_disjoint_splits(calibration_data, overlapping_data, "Calibration and evaluation")
        duplicate_sample = self.write_manifest(
            "duplicate-sample",
            [{**self.records[0], "source_id": "independent-label-but-same-file"}, *evaluation_records[1:]],
        )
        duplicate_data = load_dataset_manifest(duplicate_sample, self.root, class_names=["fake", "real"])
        with self.assertRaises(ManifestError):
            _assert_disjoint_splits(calibration_data, duplicate_data, "Calibration and evaluation")

        artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
        artifact["evaluation"]["source_ids"].append(artifact["calibration_data"]["source_ids"][0])
        artifact_path.write_text(json.dumps(artifact), encoding="utf-8")
        tampered = inspect_calibration_artifact(
            checkpoint_hash=fake_classifier.checkpoint_sha256,
            class_names=fake_classifier.class_names,
            preprocessing=fake_classifier.preprocessing_version,
            model_identifier=MODEL_IDENTIFIER,
            model_version=fake_classifier.model_version,
            artifact_path=artifact_path,
        )
        self.assertEqual(tampered["status"], "INVALID_ARTIFACT")

        artifact["status"] = "CALIBRATED"
        artifact_path.write_text(json.dumps(artifact), encoding="utf-8")
        forged_status = inspect_calibration_artifact(
            checkpoint_hash=fake_classifier.checkpoint_sha256,
            class_names=fake_classifier.class_names,
            preprocessing=fake_classifier.preprocessing_version,
            model_identifier=MODEL_IDENTIFIER,
            model_version=fake_classifier.model_version,
            artifact_path=artifact_path,
        )
        self.assertEqual(forged_status["status"], "INVALID_ARTIFACT")

    def test_independent_metric_regression_fails_closed(self):
        evaluation_records = []
        for index, (label, shade) in enumerate((
            ("real", 25), ("real", 50), ("fake", 205), ("fake", 235),
        )):
            image_path = self.root / f"reversed-eval-{index}.png"
            Image.new("RGB", (8, 8), color=(shade, shade, shade)).save(image_path)
            evaluation_records.append({"path": image_path.name, "label": label, "source_id": f"heldout-{index}"})
        evaluation_manifest = self.write_manifest("evaluation-failing", evaluation_records)

        class FakeClassifier:
            model = object()
            model_status = "READY"
            class_names = ["fake", "real"]
            model_name = "SyntheticTestModel"
            model_version = "UNIT_TEST_ONLY"
            model_identifier = MODEL_IDENTIFIER
            checkpoint_sha256 = "e" * 64
            preprocessing_version = "rgb-resize-224-imagenet-normalize-v1"

            def __init__(self, artifact_path):
                self.calibration_path = Path(artifact_path)

            def predict_logits(self, path: Path):
                with Image.open(path) as image:
                    pixel = image.convert("RGB").getpixel((0, 0))[0]
                return [4.0, -4.0] if pixel < 128 else [-4.0, 4.0]

        artifact_path = self.root / "temperature-regression.json"
        classifier = FakeClassifier(artifact_path)
        for target in (
            "ai_engine.calibration.core.MIN_CALIBRATION_SAMPLES_PER_CLASS",
            "ai_engine.calibration.core.MIN_CALIBRATION_SOURCE_GROUPS_PER_CLASS",
            "ai_engine.calibration.core.MIN_EVALUATION_SAMPLES_PER_CLASS",
            "ai_engine.calibration.core.MIN_EVALUATION_SOURCE_GROUPS_PER_CLASS",
        ):
            context = patch(target, 2)
            context.start()
            self.addCleanup(context.stop)
        with patch("ai_engine.calibration.workflow._new_classifier", return_value=classifier):
            fit_image_temperature(
                training_manifest_path=self.training_manifest,
                manifest_path=self.manifest,
                dataset_root=self.root,
                output_path=artifact_path,
            )
            result = evaluate_image_temperature(
                training_manifest_path=self.training_manifest,
                manifest_path=evaluation_manifest,
                dataset_root=self.root,
                artifact_path=artifact_path,
            )

        self.assertEqual(result["status"], "EVALUATION_FAILED")
        self.assertFalse(result["validation_gate"]["passed"])
        self.assertFalse(result["validation_gate"]["nll_nonregression"])
        status = inspect_calibration_artifact(
            checkpoint_hash=classifier.checkpoint_sha256,
            class_names=classifier.class_names,
            preprocessing=classifier.preprocessing_version,
            model_identifier=MODEL_IDENTIFIER,
            model_version=classifier.model_version,
            artifact_path=artifact_path,
        )
        self.assertEqual(status["status"], "EVALUATION_FAILED")
        self.assertTrue(status["evaluation_complete"])
        self.assertIsNotNone(status["metrics"])


class ImageInferenceCalibrationTests(unittest.TestCase):
    def test_classifier_uses_raw_softmax_once_and_withholds_pending_temperature(self):
        class FixedLogitModel(torch.nn.Module):
            def forward(self, value):
                return torch.tensor([[2.0, -1.0]], device=value.device)

        with tempfile.TemporaryDirectory() as folder:
            image_path = Path(folder) / "input.png"
            Image.new("RGB", (4, 4), color=(100, 100, 100)).save(image_path)
            classifier = DeepfakeClassifier.__new__(DeepfakeClassifier)
            classifier.model = FixedLogitModel()
            classifier.transform = lambda _image: torch.zeros((3, 4, 4))
            classifier.device = torch.device("cpu")
            classifier.class_names = ["fake", "real"]
            classifier.model_status = "READY"
            classifier.model_name = "ResNet18"
            classifier.model_identifier = MODEL_IDENTIFIER
            classifier.model_version = "NOT_REPORTED"
            classifier.checkpoint_sha256 = "c" * 64
            classifier.image_size = 224
            classifier.calibration_status = lambda: {
                "status": "INSUFFICIENT_DATA",
                "artifact_compatible": True,
                "evaluation_complete": False,
                "reason": "Independent evaluation is pending.",
            }
            result = classifier.predict(image_path)
        expected = torch.softmax(torch.tensor([2.0, -1.0]), dim=0)[0].item()
        self.assertAlmostEqual(result["fake_probability"], expected, places=6)
        self.assertEqual(result["output_type"], "softmax_from_model_logits")
        self.assertIsNone(result["calibrated_probability"])
        self.assertFalse(result["calibrated"])
        self.assertEqual(result["calibration_status"], "INSUFFICIENT_DATA")
        self.assertNotIn("model_path", result)


if __name__ == "__main__":
    unittest.main()
