from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
import io
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from threading import Barrier
from unittest.mock import patch
from pypdf import PdfReader

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from ai_engine.text.ocr import OCREngineUnavailable, extract_text_from_image
from ai_engine.dataset.split_validation import find_cross_split_source_overlap
from ai_engine.training import train_deepfake
from ai_engine.models import deepfake_classifier, gradcam
from backend.app.database.database import Base
from backend.app.database.models import Analysis, Case, ChainOfCustodyEvent, User
from backend.app.services import evidence_service
from backend.app.services import report_renderer
from backend.app.services.report_service import build_case_report, create_pdf, render_html_report


class EvidenceServiceTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.original_vault = evidence_service.EVIDENCE_VAULT
        evidence_service.EVIDENCE_VAULT = Path(self.tempdir.name) / "vault"
        self.addCleanup(setattr, evidence_service, "EVIDENCE_VAULT", self.original_vault)
        self.engine = create_engine("sqlite:///:memory:", future=True)
        Base.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        self.session_factory = sessionmaker(bind=self.engine, autoflush=False, future=True)
        self.db = self.session_factory()
        self.addCleanup(self.db.close)
        self.user = User(
            id="user-test-1",
            username="examiner",
            email="examiner@example.test",
            password_hash="not-used-in-this-test",
            role="analyst",
            is_active=True,
        )
        self.case = Case(
            id="case-test-1",
            case_number="DG-TEST-0001",
            title="Evidence integrity test",
            status="OPEN",
            priority="MEDIUM",
            owner_id=self.user.id,
        )
        self.db.add_all([self.user, self.case])
        self.db.commit()

    def test_report_distinguishes_raw_model_output_from_unvalidated_risk_scores(self):
        model_rows = dict(report_renderer._model_rows({
            "analysis_type": "IMAGE",
            "prediction": "FAKE",
            "normalized": {
                "model_output": {
                    "raw_model_probability": 0.72,
                    "calibration_status": "CALIBRATION_NOT_AVAILABLE",
                },
            },
        }))
        self.assertEqual(model_rows["Recorded score"], 0.72)
        self.assertEqual(model_rows["Score basis"], "Raw model output (uncalibrated)")
        self.assertEqual(model_rows["Calibration status"], "NOT AVAILABLE")
        self.assertIsNone(model_rows["Calibrated probability"])

        generic_output_rows = dict(report_renderer._model_rows({
            "analysis_type": "TEXT",
            "normalized": {"model_output": {"raw_score": 5.0}},
        }))
        self.assertEqual(generic_output_rows["Score basis"], "Recorded output score (uncalibrated)")

        heuristic_rows = dict(report_renderer._model_rows({
            "analysis_type": "APK",
            "risk_score": 100.0,
        }))
        self.assertEqual(heuristic_rows["Recorded score"], 100.0)
        self.assertEqual(heuristic_rows["Score basis"], "Recorded risk score (not a probability)")

    def test_pdf_uses_only_compatible_independently_evaluated_calibrated_probability(self):
        metrics = {
            "raw": {"sample_count": 4, "nll": 1.2, "brier_score": 0.4, "ece": 0.3, "accuracy": 0.5, "roc_auc": 0.5},
            "temperature_scaled": {"sample_count": 4, "nll": 0.9, "brier_score": 0.3, "ece": 0.2, "accuracy": 0.5, "roc_auc": 0.5},
        }
        calibration = {
            "status": "CALIBRATED",
            "method": "temperature_scaling",
            "integrity_verified": True,
            "temperature": 1.4,
            "artifact_compatible": True,
            "evaluation_complete": True,
            "calibration_sample_count": 80,
            "evaluation_sample_count": 40,
            "fit_metrics": metrics,
            "metrics": metrics,
            "reason": "Measured on an independent evaluation set.",
            "next_action": "Review domain limits.",
        }
        report = build_case_report(
            case=self.case,
            analyst=self.user,
            analyses=[],
            evidence_items=[],
            custody_events=[],
            report_id="DG-RPT-CALIBRATION-TEST",
            generated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        report["analysis"] = [{
            "analysis_id": "analysis-calibration-test",
            "evidence_id": "evidence-calibration-test",
            "analysis_type": "IMAGE",
            "prediction": "FAKE",
            "filename": "sample.jpg",
            "normalized": {
                "classification": {"label": "FAKE", "calibration_status": "CALIBRATED"},
                "model_output": {
                    "raw_model_probability": 0.72,
                    "calibrated_probability": 0.81,
                    "calibration_status": "CALIBRATED",
                    "calibration": calibration,
                },
                "calibration": calibration,
            },
        }]
        report["evidence"] = [{
            "evidence_id": "evidence-calibration-test",
            "analysis_id": "analysis-calibration-test",
            "original_filename": "sample.jpg",
            "modality": "IMAGE",
            "mime_type": "image/jpeg",
            "size_bytes": 0,
            "sha256": "a" * 64,
            "status": "PRESERVED",
        }]
        extracted = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(create_pdf(report)), strict=True).pages)
        compact = " ".join(extracted.split())
        self.assertIn("CALIBRATED", compact)
        self.assertIn("0.81", compact)
        self.assertIn("Evaluation NLL (raw / scaled)", compact)
        self.assertIn("Calibration-fit ECE (raw / scaled)", compact)

        pending = {**calibration, "status": "VALIDATION_PENDING", "evaluation_complete": False}
        pending_rows = dict(report_renderer._model_rows({
            "analysis_type": "IMAGE",
            "normalized": {
                "model_output": {
                    "raw_model_probability": 0.72,
                    "calibrated_probability": 0.81,
                    "calibration": pending,
                },
            },
        }))
        self.assertEqual(pending_rows["Calibration status"], "INSUFFICIENT_DATA")
        self.assertIsNone(pending_rows["Calibrated probability"])

    def test_original_is_separate_and_hashes_match(self):
        source = Path(self.tempdir.name) / "upload.bin"
        source.write_bytes(b"preserve these submitted bytes")
        expected = hashlib.sha256(source.read_bytes()).hexdigest()
        evidence = evidence_service.acquire_file_evidence(
            self.db,
            user=self.user,
            case=self.case,
            modality="IMAGE",
            filename="../unsafe/name.bin",
            mime_type="application/octet-stream",
            source_path=source,
        )
        original = evidence_service.private_path(evidence.original_relative_path)
        working = evidence_service.private_path(evidence.working_relative_path)
        self.assertEqual(evidence.sha256, expected)
        self.assertEqual(evidence_service.sha256_file(original), expected)
        self.assertEqual(evidence_service.sha256_file(working), expected)
        self.assertNotEqual(original, working)
        self.assertEqual(evidence.original_filename, "name.bin")

    def test_image_classifier_is_loaded_once_per_checkpoint(self):
        checkpoint = (Path(self.tempdir.name) / "checkpoint.pth").resolve()
        cache_key = str(checkpoint)
        self.addCleanup(deepfake_classifier._CLASSIFIER_CACHE.pop, cache_key, None)
        with patch.object(deepfake_classifier, "DeepfakeClassifier") as constructor:
            constructor.return_value.predict.return_value = {"status": "READY"}
            first = deepfake_classifier.run_deepfake_classification(Path("first.png"), checkpoint)
            second = deepfake_classifier.run_deepfake_classification(Path("second.png"), checkpoint)
        self.assertEqual(first, {"status": "READY"})
        self.assertEqual(second, {"status": "READY"})
        constructor.assert_called_once_with(model_path=checkpoint)
        self.assertEqual(constructor.return_value.predict.call_count, 2)

    def test_gradcam_model_is_loaded_once_and_generation_is_serialized(self):
        checkpoint = (Path(self.tempdir.name) / "gradcam-checkpoint.pth").resolve()
        cache_key = str(checkpoint)
        self.addCleanup(gradcam._GRADCAM_CACHE.pop, cache_key, None)
        with patch.object(gradcam, "GradCAM") as constructor:
            constructor.return_value.generate.return_value = {"status": "READY"}
            first = gradcam.run_gradcam(Path("first.png"), Path("first-cam.png"), checkpoint)
            second = gradcam.run_gradcam(Path("second.png"), Path("second-cam.png"), checkpoint)
        self.assertEqual(first, {"status": "READY"})
        self.assertEqual(second, {"status": "READY"})
        constructor.assert_called_once_with(model_path=checkpoint)
        self.assertEqual(constructor.return_value.generate.call_count, 2)

    def test_dataset_split_validation_detects_source_video_overlap(self):
        overlap = find_cross_split_source_overlap({
            "train": ["real_097_frame_000079.jpg", "fake_183_033_frame_000001.jpg"],
            "validation": ["real_183_frame_000065.jpg"],
            "test": ["fake_097_252_frame_000079.jpg"],
        })
        self.assertEqual(overlap["097"], ("test", "train"))
        self.assertEqual(overlap["183"], ("train", "validation"))
        self.assertNotIn("033", overlap)

    def test_image_training_loader_rejects_known_cross_split_video_ids(self):
        root = Path(self.tempdir.name) / "dataset"
        for split in ("train", "validation", "test"):
            (root / split).mkdir(parents=True)

        class DatasetFixture:
            classes = ["fake", "real"]
            class_to_idx = {"fake": 0, "real": 1}

            def __init__(self, samples):
                self.samples = samples
                self.targets = [label for _path, label in samples]

        splits = [
            DatasetFixture([("real_097_frame_000079.jpg", 1), ("fake_183_033_frame_000001.jpg", 0)]),
            DatasetFixture([("real_183_frame_000065.jpg", 1), ("fake_252_253_frame_000001.jpg", 0)]),
            DatasetFixture([("fake_097_252_frame_000079.jpg", 0), ("real_266_frame_000001.jpg", 1)]),
        ]
        with patch.multiple(
            train_deepfake,
            TRAIN_DIR=root / "train",
            VAL_DIR=root / "validation",
            TEST_DIR=root / "test",
        ), patch.object(train_deepfake.datasets, "ImageFolder", side_effect=splits):
            with self.assertRaisesRegex(ValueError, "source-video IDs cross"):
                train_deepfake.load_datasets()

    def test_custody_chain_detects_event_edit(self):
        source = Path(self.tempdir.name) / "evidence.dat"
        source.write_bytes(b"custody")
        evidence_service.acquire_file_evidence(
            self.db,
            user=self.user,
            case=self.case,
            modality="AUDIO",
            filename=source.name,
            mime_type="application/octet-stream",
            source_path=source,
        )
        events = self.db.query(ChainOfCustodyEvent).all()
        self.assertTrue(evidence_service.verify_custody_events(events)["valid"])
        events[0].details_json = '{"edited":true}'
        self.db.commit()
        result = evidence_service.verify_custody_events(events)
        self.assertFalse(result["valid"])
        self.assertIn("EVENT_HASH_MISMATCH", {problem["problem"] for problem in result["problems"]})

    def test_concurrent_custody_appends_keep_unique_sequences_and_hash_links(self):
        database_file = Path(self.tempdir.name) / "concurrent-custody.sqlite3"
        engine = create_engine(
            f"sqlite:///{database_file.as_posix()}",
            connect_args={"check_same_thread": False, "timeout": 30.0},
            pool_size=16,
            max_overflow=0,
            future=True,
        )
        Base.metadata.create_all(engine)
        self.addCleanup(engine.dispose)
        session_factory = sessionmaker(bind=engine, autoflush=False, future=True)
        with session_factory() as session:
            actor = User(
                id="concurrent-user",
                username="concurrent_examiner",
                email="concurrent@example.test",
                password_hash="unused",
                role="analyst",
                is_active=True,
            )
            case = Case(
                id="concurrent-case",
                case_number="DG-CONCURRENT-0001",
                title="Concurrent custody test",
                status="OPEN",
                priority="MEDIUM",
                owner_id=actor.id,
            )
            session.add_all([actor, case])
            session.commit()

        worker_count = 16
        start = Barrier(worker_count)

        def append_event(index: int) -> int:
            session = session_factory()
            try:
                actor = session.query(User).filter(User.id == "concurrent-user").one()
                case = session.query(Case).filter(Case.id == "concurrent-case").one()
                start.wait(timeout=15)
                event = evidence_service.append_custody_event(
                    session,
                    action="CONCURRENT_TEST_EVENT",
                    actor=actor,
                    case=case,
                    details={"worker": index},
                )
                return event.sequence_no
            finally:
                session.close()

        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            inserted_sequences = list(executor.map(append_event, range(worker_count)))

        with session_factory() as session:
            events = (
                session.query(ChainOfCustodyEvent)
                .filter(ChainOfCustodyEvent.chain_key == "case:concurrent-case")
                .order_by(ChainOfCustodyEvent.sequence_no.asc())
                .all()
            )

        self.assertEqual(sorted(inserted_sequences), list(range(1, worker_count + 1)))
        self.assertEqual([event.sequence_no for event in events], list(range(1, worker_count + 1)))
        for previous, current in zip(events, events[1:]):
            self.assertEqual(current.previous_event_hash, previous.event_hash)
        self.assertTrue(evidence_service.verify_custody_events(events)["valid"])

    def test_ocr_classifies_a_missing_tesseract_executable(self):
        from PIL import Image
        from pytesseract.pytesseract import TesseractNotFoundError
        from unittest.mock import patch

        image_path = Path(self.tempdir.name) / "ocr-fixture.png"
        Image.new("RGB", (4, 4), color=(255, 255, 255)).save(image_path)
        with patch(
            "ai_engine.text.ocr.pytesseract.image_to_string",
            side_effect=TesseractNotFoundError(),
        ):
            with self.assertRaises(OCREngineUnavailable):
                extract_text_from_image(image_path)

    def test_completion_persists_normalized_analysis_and_integrity(self):
        source = Path(self.tempdir.name) / "evidence.dat"
        source.write_bytes(b"source bytes")
        evidence = evidence_service.acquire_file_evidence(
            self.db,
            user=self.user,
            case=self.case,
            modality="URL",
            filename=source.name,
            mime_type="application/octet-stream",
            source_path=source,
        )
        analysis = Analysis(
            case_id=self.case.id,
            analysis_type="IMAGE",
            filename=source.name,
            prediction="NOT_REPORTED",
            risk_score=None,
            risk_level="NOT_ASSESSED",
            result_json='{"status":"COMPLETED","evidence":["byte-level analysis ran"]}',
        )
        normalized = evidence_service.complete_evidence_analysis(
            self.db,
            evidence=evidence,
            analysis=analysis,
            user=self.user,
            report={"status": "COMPLETED", "evidence": ["byte-level analysis ran"]},
        )
        self.assertEqual(normalized["integrity"]["status"], "VERIFIED")
        self.assertEqual(normalized["confidence"]["calibration_status"], "NOT_APPLICABLE")
        self.assertEqual(normalized["controlled_assessment"], "INCONCLUSIVE")
        self.assertEqual(normalized["model_output"]["calibrated_probability"], None)
        self.assertEqual(normalized["uncertainty"]["status"], "NOT_QUANTIFIED")
        self.assertEqual(normalized["tool"]["name"], "DeepGuard AI")
        self.assertTrue(normalized["timestamp"])
        self.assertEqual(analysis.sha256, evidence.sha256)
        self.assertEqual(evidence.analysis_id, analysis.id)

    def test_report_pdf_is_a_searchable_pdf_document(self):
        report = build_case_report(
            case=self.case,
            analyst=self.user,
            analyses=[],
            evidence_items=[],
            custody_events=[],
            report_id="DG-RPT-TEST",
            generated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        repeated = build_case_report(
            case=self.case,
            analyst=self.user,
            analyses=[],
            evidence_items=[],
            custody_events=[],
            report_id="DG-RPT-TEST",
            generated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        self.assertEqual(
            json.dumps(report, sort_keys=True, separators=(",", ":")),
            json.dumps(repeated, sort_keys=True, separators=(",", ":")),
        )
        content = create_pdf(report)
        self.assertTrue(content.startswith(b"%PDF-1.4"))
        self.assertIn(b"xref", content)
        self.assertTrue(content.rstrip().endswith(b"%%EOF"))
        reader = PdfReader(io.BytesIO(content), strict=True)
        self.assertGreaterEqual(len(reader.pages), 2)
        extracted = "\n".join(page.extract_text() or "" for page in reader.pages)
        self.assertIn("DEEPGUARD AI", extracted)
        self.assertIn("case-test-1", extracted)
        self.assertIn("DG-RPT-TEST", extracted)
        self.assertIn("INCONCLUSIVE", extracted)
        self.assertIn("GENERATED", extracted)
        self.assertIn("DeepGuard AI Forensic Report", reader.metadata.title)
        self.assertIsNotNone(reader.metadata.creation_date)

    def test_report_pdf_repeats_audit_headers_across_pages(self):
        report = build_case_report(
            case=self.case,
            analyst=self.user,
            analyses=[],
            evidence_items=[],
            custody_events=[],
            report_id="DG-RPT-AUDIT-PAGES",
            generated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        report["audit"] = [
            {
                "timestamp": f"2026-01-01T00:00:{index % 60:02d}.{index:06d}Z",
                "action": f"AUDIT_PAGE_EVENT_{index:03d}_ANALYSIS_ARTIFACT_ACCESSED",
                "actor_name": "fixture-analyst",
                "resource_id": f"31c2db0d-fb06-4291-8dab-664867f8095c-evidence-{index:03d}",
                "status": "RECORDED",
            }
            for index in range(500)
        ]

        reader = PdfReader(io.BytesIO(create_pdf(report)), strict=True)
        event_pages = [
            page.extract_text() or ""
            for page in reader.pages
            if "AUDIT_PAGE_EVENT_" in (page.extract_text() or "")
        ]
        self.assertGreaterEqual(len(event_pages), 2)
        for page_text in event_pages:
            self.assertIn("Timestamp", page_text)
            self.assertIn("Action", page_text)
            self.assertIn("Resource", page_text)
            self.assertIn("Status", page_text)

    def test_report_pdf_embeds_only_verified_original_and_existing_case_artifacts(self):
        from PIL import Image

        vault = Path(self.tempdir.name) / "vault"
        project = Path(self.tempdir.name) / "project"
        storage = project / "storage"
        original_path = vault / "originals" / "evidence-test-1" / "original.jpg"
        original_path.parent.mkdir(parents=True)
        Image.new("RGB", (320, 120), color=(30, 90, 140)).save(original_path, format="JPEG")
        image_hash = hashlib.sha256(original_path.read_bytes()).hexdigest()
        artifact_dir = storage / "forensics" / image_hash
        artifact_dir.mkdir(parents=True)
        Image.new("RGB", (160, 120), color=(180, 90, 40)).save(artifact_dir / "ela_heatmap.jpg", format="JPEG")
        other_case_hash = "b" * 64
        other_case_dir = storage / "forensics" / other_case_hash
        other_case_dir.mkdir(parents=True)
        Image.new("RGB", (100, 100), color=(20, 140, 60)).save(other_case_dir / "private.jpg", format="JPEG")

        with patch.object(evidence_service, "EVIDENCE_VAULT", vault), \
             patch.object(report_renderer, "PROJECT_ROOT", project), \
             patch.object(report_renderer, "STORAGE_DIR", storage):
            report = {
                "report_version": "2.0",
                "software_version": "1.0.0",
                "report_id": "DG-RPT-IMAGE-TEST",
                "generated_at": "2026-01-01T00:00:00Z",
                "case": {"case_id": "case-image-1", "case_number": "DG-IMG-001", "title": "Image fixture", "status": "OPEN"},
                "analyst": {"username": "fixture-analyst"},
                "executive_summary": {
                    "overall_assessment": "INCONCLUSIVE",
                    "assessment_source": "AUTOMATED_DEFAULT_INCONCLUSIVE",
                    "evidence_examined": 1,
                    "analysis_records": 1,
                    "modalities_analyzed": ["IMAGE"],
                    "evidence_quality": "UNASSESSED",
                },
                "evidence": [{
                    "evidence_id": "evidence-test-1",
                    "storage_identifier": "evidence-test-1",
                    "analysis_id": "analysis-image-1",
                    "modality": "IMAGE",
                    "original_filename": "original.jpg",
                    "mime_type": "image/jpeg",
                    "size_bytes": original_path.stat().st_size,
                    "sha256": image_hash,
                    "original_storage_reference": "originals/evidence-test-1/original.jpg",
                    "acquired_at": "2026-01-01T00:00:00Z",
                    "status": "PRESERVED",
                    "acquisition_metadata": {"format": "JPEG", "dimensions": [320, 120]},
                }],
                "analysis": [{
                    "analysis_id": "analysis-image-1",
                    "analysis_type": "IMAGE",
                    "prediction": "NOT_REPORTED",
                    "evidence_id": "evidence-test-1",
                    "normalized": {
                        "classification": {"label": "NOT_REPORTED", "calibration_status": "CALIBRATION_NOT_AVAILABLE"},
                        "model_output": {"raw_score": None, "calibration_status": "CALIBRATION_NOT_AVAILABLE"},
                        "evidence_quality": {"level": "UNASSESSED", "integrity_status": "VERIFIED"},
                    },
                    "source_report": {
                        "metadata": {"format": "JPEG", "dimensions": [320, 120]},
                        "visual_artifacts": {
                            "ela": f"storage/forensics/{image_hash}/ela_heatmap.jpg",
                            "missing": f"storage/forensics/{image_hash}/not-generated.jpg",
                            "outside": "storage/forensics/other-case/face.jpg",
                            "traversal": f"storage/forensics/{image_hash}/../../outside.jpg",
                            "other_case_traversal": f"storage/forensics/{image_hash}/../../forensics/{other_case_hash}/private.jpg",
                        },
                    },
                }],
                "findings": [],
                "fusion": {"status": "NOT_AVAILABLE"},
                "confidence": {"status": "NOT_VALIDATED", "calibration_status": "CALIBRATION_NOT_AVAILABLE"},
                "uncertainty": ["Calibration unavailable."],
                "limitations": ["Fixture evidence for renderer validation."],
                "recommendations": [],
                "conclusion": {"assessment": "INCONCLUSIVE", "interpretation": "No analyst interpretation was supplied."},
                "chain_of_custody": {"events": [], "verification": {"valid": True, "event_count": 0, "chains_checked": 0}},
                "audit": [],
            }
            content = create_pdf(report)
            html_content = render_html_report(report).decode("utf-8")

        reader = PdfReader(io.BytesIO(content), strict=True)
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
        compact_text = " ".join(text.split())
        for page in reader.pages[1:]:
            self.assertIn("DIGITAL FORENSICS", page.extract_text() or "")
        self.assertIn("Original evidence preview - original.jpg", text)
        self.assertIn("Derived forensic visualization - Error Level Analysis (ELA)", compact_text)
        self.assertIn("Chain verification: NOT_RECORDED", compact_text)
        self.assertNotIn("not-generated.jpg", text)
        self.assertNotIn("other-case", text)
        self.assertNotIn("outside.jpg", text)
        self.assertNotIn("private.jpg", text)
        self.assertIn("data:image/jpeg;base64,", html_content)
        self.assertIn("Figure 1.", html_content)
        self.assertIn("Figure 2.", html_content)
        self.assertNotIn("not-generated.jpg", html_content)
        self.assertNotIn("private.jpg", html_content)
        image_objects = []
        for page in reader.pages:
            resources = page.get("/Resources", {})
            xobjects = resources.get("/XObject", {})
            image_objects.extend(
                value for value in xobjects.values()
                if value.get_object().get("/Subtype") == "/Image"
            )
        self.assertGreaterEqual(len(image_objects), 2)

    def test_html_report_escapes_untrusted_case_data_and_embeds_snapshot(self):
        self.case.title = '<script>alert("case")</script>'
        report = build_case_report(
            case=self.case,
            analyst=self.user,
            analyses=[],
            evidence_items=[],
            custody_events=[],
            report_id="DG-RPT-HTML",
            generated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        content = render_html_report(report).decode("utf-8")
        self.assertIn("&lt;script&gt;", content)
        self.assertNotIn("<script>alert", content)
        self.assertIn("&quot;overall_assessment&quot;: &quot;INCONCLUSIVE&quot;", content)


if __name__ == "__main__":
    unittest.main()
