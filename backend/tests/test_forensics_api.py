from __future__ import annotations

import tempfile
import unittest
import io
import wave
import zipfile
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import DEFAULT, patch

from fastapi.testclient import TestClient
from pypdf import PdfReader
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database.database import Base, engine as app_engine, get_db
from backend.app.database.models import Analysis, Case, ChainOfCustodyEvent, Evidence, User, utc_now
from backend.app.main import app
from backend.app import main as main_module
from backend.app.services import evidence_service, report_service
from ai_engine.text.ocr import OCREngineUnavailable
from backend.app.api.audio import _derive_audio_risk
from backend.app.api.video import _derive_video_risk


class ForensicApiTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        # The app's production engine is touched by TestClient startup even though
        # API requests use an isolated in-memory test database.
        app_engine.dispose()
        super().tearDownClass()

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        vault = Path(self.tempdir.name) / "vault"
        self.evidence_vault_original = evidence_service.EVIDENCE_VAULT
        self.report_vault_original = report_service.EVIDENCE_VAULT
        evidence_service.EVIDENCE_VAULT = vault
        report_service.EVIDENCE_VAULT = vault
        self.addCleanup(setattr, evidence_service, "EVIDENCE_VAULT", self.evidence_vault_original)
        self.addCleanup(setattr, report_service, "EVIDENCE_VAULT", self.report_vault_original)

        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            future=True,
        )
        Base.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        self.Session = sessionmaker(bind=self.engine, autoflush=False, future=True)

        def override_get_db():
            session = self.Session()
            try:
                yield session
            finally:
                session.close()

        app.dependency_overrides[get_db] = override_get_db
        self.addCleanup(app.dependency_overrides.clear)
        self.client = TestClient(app, client=(f"test-{id(self)}", 50000))
        self.addCleanup(self.client.close)

    def register(self, username="forensic_analyst", email="analyst@example.com", password="forensic-password-123"):
        response = self.client.post("/auth/register", json={
            "username": username,
            "email": email,
            "password": password,
        })
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        login = self.client.post("/auth/login", json={"username": username, "password": password})
        self.assertEqual(login.status_code, 200, login.text)
        return payload["access_token"], payload["user_id"]

    def make_case(self, user_id: str) -> str:
        session = self.Session()
        try:
            case = Case(
                id="case-api-test",
                case_number="DG-API-0001",
                title="API report test",
                status="OPEN",
                priority="MEDIUM",
                owner_id=user_id,
            )
            session.add(case)
            session.commit()
            return case.id
        finally:
            session.close()

    def test_authentication_case_access_and_report_exports(self):
        self.assertEqual(self.client.get("/api/cases").status_code, 401)
        token, user_id = self.register()
        headers = {"Authorization": f"Bearer {token}"}
        invalid_login = self.client.post(
            "/auth/login",
            json={"username": "forensic_analyst", "password": "incorrect-password"},
        )
        self.assertEqual(invalid_login.status_code, 401)
        self.assertIn("detail", invalid_login.json())

        created = self.client.post(
            "/api/cases",
            headers=headers,
            json={"title": "Credential phishing review", "description": "API integration fixture", "priority": "MEDIUM"},
        )
        self.assertEqual(created.status_code, 201, created.text)
        case_id = created.json()["case"]["id"]
        listed = self.client.get("/api/cases", headers=headers)
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertIn(case_id, {item["id"] for item in listed.json()["cases"]})
        selected = self.client.get(f"/api/cases/{case_id}", headers=headers)
        self.assertEqual(selected.status_code, 200, selected.text)
        self.assertEqual(selected.json()["case"]["id"], case_id)

        for _ in range(12):
            self.assertEqual(
                self.client.get(f"/api/forensics/cases/{case_id}/chain", headers=headers).status_code,
                200,
            )

        generated = self.client.post(
            f"/api/reports/case/{case_id}/forensic",
            headers=headers,
            json={"assessment": "INCONCLUSIVE", "interpretation": ""},
        )
        self.assertEqual(generated.status_code, 200, generated.text)
        report_id = generated.json()["report"]["report_id"]
        self.assertEqual(generated.json()["html_url"], f"/api/reports/{report_id}/forensic.html")

        json_response = self.client.get(f"/api/reports/{report_id}/forensic.json", headers=headers)
        self.assertEqual(json_response.status_code, 200, json_response.text)
        self.assertEqual(json_response.json()["executive_summary"]["overall_assessment"], "INCONCLUSIVE")
        html_response = self.client.get(f"/api/reports/{report_id}/forensic.html", headers=headers)
        self.assertEqual(html_response.status_code, 200, html_response.text)
        self.assertIn("INCONCLUSIVE", html_response.text)
        self.assertEqual(html_response.headers["x-content-sha256"], hashlib.sha256(html_response.content).hexdigest())
        self.assertIn("attachment;", html_response.headers["content-disposition"])
        pdf_response = self.client.get(f"/api/reports/{report_id}/forensic.pdf", headers=headers)
        self.assertEqual(pdf_response.status_code, 200, pdf_response.text)
        self.assertTrue(pdf_response.content.startswith(b"%PDF-1.4"))
        pdf_text = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(pdf_response.content)).pages)
        self.assertIn("INCONCLUSIVE", pdf_text)
        self.assertIn(case_id, pdf_text)

        bundle = self.client.get(f"/api/forensics/cases/{case_id}/export.zip", headers=headers)
        self.assertEqual(bundle.status_code, 200, bundle.text)
        with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
            bundle_manifest_bytes = archive.read("bundle_manifest.json")
            bundle_manifest = json.loads(bundle_manifest_bytes)
            self.assertEqual(
                bundle.headers.get("x-bundle-manifest-sha256"),
                hashlib.sha256(bundle_manifest_bytes).hexdigest(),
            )
            packaged_names = set(archive.namelist())
            self.assertIn(f"reports/{report_id}.json", packaged_names)
            self.assertIn(f"reports/{report_id}.pdf", packaged_names)
            self.assertIn("custody/chain.json", packaged_names)
            for entry in bundle_manifest["entries"]:
                self.assertEqual(
                    hashlib.sha256(archive.read(entry["path"])).hexdigest(),
                    entry["sha256"],
                    entry["path"],
                )
            self.assertTrue(bundle_manifest["chain_verification"]["valid"])

        summary_pdf = self.client.get(
            f"/api/reports/{report_id}/forensic.pdf?view=summary",
            headers=headers,
        )
        self.assertEqual(summary_pdf.status_code, 200, summary_pdf.text)
        self.assertEqual(
            summary_pdf.headers.get("x-report-json-sha256"),
            json_response.headers.get("x-content-sha256"),
        )
        summary_reader = PdfReader(io.BytesIO(summary_pdf.content))
        summary_text = "\n".join(page.extract_text() or "" for page in summary_reader.pages)
        self.assertIn("review view shows the first and last five", summary_text)
        self.assertIn("Audit Summary", summary_text)
        self.assertIn("4 events", summary_text)
        self.assertIn("retained in", summary_text)
        self.assertIn("Review View and Limitations", summary_text)
        self.assertNotIn("Evidence Examination", summary_text)

        verify = self.client.get(f"/api/forensics/cases/{case_id}/chain/verify", headers=headers)
        self.assertEqual(verify.status_code, 200, verify.text)
        self.assertTrue(verify.json()["verification"]["valid"])
        self.assertEqual(self.client.get(f"/api/reports/{report_id}/forensic.json").status_code, 401)

    def test_case_archive_restore_preserves_case_and_custody_history(self):
        token, user_id = self.register()
        case_id = self.make_case(user_id)
        headers = {"Authorization": f"Bearer {token}"}

        archived = self.client.delete(f"/api/cases/{case_id}", headers=headers)
        self.assertEqual(archived.status_code, 200, archived.text)
        self.assertIsNotNone(archived.json()["case"]["archived_at"])
        self.assertNotIn(case_id, {item["id"] for item in self.client.get("/api/cases", headers=headers).json()["cases"]})
        archived_list = self.client.get("/api/cases?include_archived=true", headers=headers)
        self.assertEqual(archived_list.status_code, 200, archived_list.text)
        self.assertIsNotNone(next(item for item in archived_list.json()["cases"] if item["id"] == case_id)["archived_at"])
        self.assertEqual(
            self.client.patch(f"/api/cases/{case_id}", headers=headers, json={"title": "Should not update"}).status_code,
            404,
        )

        restored = self.client.post(f"/api/cases/{case_id}/restore", headers=headers)
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertIsNone(restored.json()["case"]["archived_at"])
        self.assertIn(case_id, {item["id"] for item in self.client.get("/api/cases", headers=headers).json()["cases"]})

        verification = self.client.get(f"/api/forensics/cases/{case_id}/chain/verify", headers=headers)
        self.assertEqual(verification.status_code, 200, verification.text)
        self.assertTrue(verification.json()["verification"]["valid"])
        with self.Session() as session:
            actions = [
                event.action
                for event in session.query(ChainOfCustodyEvent)
                .filter(ChainOfCustodyEvent.case_id == case_id)
                .order_by(ChainOfCustodyEvent.sequence_no.asc())
                .all()
            ]
        self.assertIn("CASE_ARCHIVED", actions)
        self.assertIn("CASE_RESTORED", actions)

    def test_examiner_finding_reviews_are_append_only_case_authorized_and_exported(self):
        token, user_id = self.register()
        case_id = self.make_case(user_id)
        headers = {"Authorization": f"Bearer {token}"}
        finding = {
            "finding_id": "F-REVIEW-001",
            "observation": "A prototype model returned a raw score.",
            "effect": "UNKNOWN",
            "interpretation": "This is not calibrated forensic certainty.",
        }
        normalized = json.dumps({"findings": [finding]}, sort_keys=True)
        session = self.Session()
        try:
            analysis = Analysis(
                case_id=case_id,
                analysis_type="IMAGE",
                filename="review-fixture.png",
                sha256="a" * 64,
                prediction="INCONCLUSIVE",
                result_json=json.dumps({"findings": [finding]}),
            )
            session.add(analysis)
            session.flush()
            evidence = Evidence(
                evidence_id="EV-REVIEW-001",
                case_id=case_id,
                analysis_id=analysis.id,
                uploader_id=user_id,
                modality="IMAGE",
                original_filename="review-fixture.png",
                mime_type="image/png",
                extension=".png",
                size_bytes=0,
                sha256="a" * 64,
                status="ANALYZED",
                normalized_result_json=normalized,
            )
            session.add(evidence)
            session.commit()
        finally:
            session.close()

        created = self.client.post(
            "/api/forensics/evidence/EV-REVIEW-001/reviews",
            headers=headers,
            json={"finding_id": "F-REVIEW-001", "decision": "CORRECTED", "corrected_text": "Raw score only; no forensic confidence claim.", "rationale": "The output is uncalibrated and cannot support the original wording."},
        )
        self.assertEqual(created.status_code, 201, created.text)
        self.assertFalse(created.json()["ai_finding_modified"])
        self.assertTrue(created.json()["review"]["integrity_valid"])
        self.assertEqual(created.json()["review"]["original_finding"], finding)

        reviewer_token, _reviewer_id = self.register("reviewer_account", "reviewer@example.com")
        added = self.client.put(
            f"/api/cases/{case_id}/members",
            headers=headers,
            json={"email": "reviewer@example.com", "permission": "reviewer"},
        )
        self.assertEqual(added.status_code, 200, added.text)
        reviewer_headers = {"Authorization": f"Bearer {reviewer_token}"}
        self.assertEqual(
            self.client.post(
                "/api/forensics/evidence/EV-REVIEW-001/reviews",
                headers=reviewer_headers,
                json={"finding_id": "F-REVIEW-001", "decision": "ACCEPTED", "rationale": "Read-only reviewers cannot submit decisions."},
            ).status_code,
            404,
        )
        history = self.client.get(f"/api/forensics/cases/{case_id}/reviews", headers=reviewer_headers)
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(history.json()["count"], 1)

        report = self.client.post(
            f"/api/reports/case/{case_id}/forensic",
            headers=headers,
            json={"assessment": "INCONCLUSIVE", "interpretation": ""},
        )
        self.assertEqual(report.status_code, 200, report.text)
        report_id = report.json()["report"]["report_id"]
        report_json = self.client.get(f"/api/reports/{report_id}/forensic.json", headers=headers)
        self.assertEqual(report_json.status_code, 200, report_json.text)
        snapshot = report_json.json()
        self.assertEqual(snapshot["examiner_review_summary"]["review_count"], 1)
        self.assertEqual(snapshot["examiner_finding_reviews"][0]["corrected_text"], "Raw score only; no forensic confidence claim.")

        package = self.client.get(f"/api/forensics/cases/{case_id}/export.zip", headers=headers)
        self.assertEqual(package.status_code, 200, package.text)
        with zipfile.ZipFile(io.BytesIO(package.content)) as archive:
            packaged_reviews = json.loads(archive.read("reviews/finding_review_history.json"))
            self.assertEqual(packaged_reviews["review_count"], 1)
            self.assertTrue(packaged_reviews["ai_findings_are_preserved"])
            self.assertEqual(packaged_reviews["reviews"][0]["original_finding"]["observation"], finding["observation"])

        with self.Session() as session:
            stored = session.query(Evidence).filter(Evidence.evidence_id == "EV-REVIEW-001").one()
            self.assertEqual(stored.normalized_result_json, normalized)

    def test_clear_history_removes_live_analysis_but_preserves_evidence_and_report_snapshot(self):
        token, user_id = self.register()
        case_id = self.make_case(user_id)
        headers = {"Authorization": f"Bearer {token}"}
        from PIL import Image

        image_fixture = io.BytesIO()
        Image.new("RGB", (4, 4), color=(245, 245, 245)).save(image_fixture, format="PNG")
        original_bytes = image_fixture.getvalue()
        original_relative_path = "originals/evidence-api-test-001.png"
        original_path = evidence_service.EVIDENCE_VAULT / original_relative_path
        original_path.parent.mkdir(parents=True, exist_ok=True)
        original_path.write_bytes(original_bytes)
        evidence_hash = hashlib.sha256(original_bytes).hexdigest()
        analysis = Analysis(
            case_id=case_id,
            analysis_type="IMAGE",
            filename="sample.png",
            sha256=evidence_hash,
            prediction="INCONCLUSIVE",
            result_json='{"prediction":"INCONCLUSIVE","method":"test fixture"}',
        )
        with self.Session() as session:
            session.add(analysis)
            session.flush()
            session.add(Evidence(
                evidence_id="evidence-api-test-001",
                case_id=case_id,
                analysis_id=analysis.id,
                uploader_id=user_id,
                modality="image",
                original_filename="sample.png",
                mime_type="image/png",
                extension=".png",
                size_bytes=len(original_bytes),
                sha256=evidence_hash,
                analyzed_at=utc_now(),
                status="ANALYZED",
                original_relative_path=original_relative_path,
                normalized_result_json='{"method":"test fixture"}',
            ))
            session.commit()

        generated = self.client.post(
            f"/api/reports/case/{case_id}/forensic",
            headers=headers,
            json={"assessment": "INCONCLUSIVE", "interpretation": ""},
        )
        self.assertEqual(generated.status_code, 200, generated.text)
        report_id = generated.json()["report"]["report_id"]
        snapshot_before = self.client.get(f"/api/reports/{report_id}/forensic.json", headers=headers)
        self.assertEqual(snapshot_before.status_code, 200, snapshot_before.text)

        cleared = self.client.delete(f"/api/reports/case/{case_id}", headers=headers)
        self.assertEqual(cleared.status_code, 200, cleared.text)
        self.assertEqual(cleared.json()["deleted_analysis_count"], 1)
        self.assertEqual(cleared.json()["cleared_evidence_output_count"], 1)
        history = self.client.get(f"/api/reports/case/{case_id}", headers=headers)
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(history.json()["count"], 0)

        evidence = self.client.get(f"/api/forensics/cases/{case_id}/evidence", headers=headers)
        self.assertEqual(evidence.status_code, 200, evidence.text)
        preserved = evidence.json()["evidence"][0]
        self.assertEqual(preserved["evidence_id"], "evidence-api-test-001")
        self.assertEqual(preserved["status"], "PRESERVED")
        self.assertIsNone(preserved["analysis_id"])
        self.assertNotIn("forensic_result", preserved)
        self.assertTrue(original_path.is_file())
        self.assertEqual(hashlib.sha256(original_path.read_bytes()).hexdigest(), evidence_hash)

        old_snapshot = self.client.get(f"/api/reports/{report_id}/forensic.json", headers=headers)
        self.assertEqual(old_snapshot.status_code, 200, old_snapshot.text)
        self.assertEqual(old_snapshot.json(), snapshot_before.json())
        verification = self.client.get(f"/api/forensics/cases/{case_id}/chain/verify", headers=headers)
        self.assertEqual(verification.status_code, 200, verification.text)
        self.assertTrue(verification.json()["verification"]["valid"])

    def test_detailed_health_reports_readiness_without_paths(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/health").json()["status"], "healthy")
        self.assertEqual(self.client.get("/docs").status_code, 200)
        self.assertEqual(self.client.get("/openapi.json").status_code, 200)
        response = self.client.get("/health/detailed")
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertIn(payload["status"], {"healthy", "degraded"})
        self.assertIn("database", payload["checks"])
        self.assertIn("models", payload["checks"])
        self.assertNotIn("path", response.text.lower())

    def test_uncalibrated_audio_video_scores_are_not_persisted_as_risk(self):
        audio = _derive_audio_risk({"prediction": "FAKE", "fake_probability": 0.91})
        video = _derive_video_risk({"temporal_analysis": {"mean_fake_probability": 0.91}})
        self.assertEqual(audio, ("FAKE", None, "NOT_CALIBRATED"))
        self.assertEqual(video, ("fake", None, "NOT_CALIBRATED"))

    def test_cors_preflight_allows_the_documented_frontend_origins(self):
        for origin in ("http://127.0.0.1:5500", "http://localhost:5500"):
            response = self.client.options(
                "/auth/login",
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "authorization,content-type",
                },
            )
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.headers.get("access-control-allow-origin"), origin)
            self.assertIn("POST", response.headers.get("access-control-allow-methods", ""))

    def test_repeated_evidence_and_chain_views_preserve_audited_sequence(self):
        token, user_id = self.register()
        case_id = self.make_case(user_id)
        headers = {
            "Authorization": f"Bearer {token}",
            "Origin": "http://127.0.0.1:5500",
        }
        self.assertEqual(self.client.get(f"/api/forensics/cases/{case_id}/evidence").status_code, 401)
        self.assertEqual(self.client.get(f"/api/forensics/cases/{case_id}/chain").status_code, 401)

        for _ in range(5):
            evidence = self.client.get(f"/api/forensics/cases/{case_id}/evidence", headers=headers)
            self.assertEqual(evidence.status_code, 200, evidence.text)
            self.assertEqual(evidence.headers.get("access-control-allow-origin"), "http://127.0.0.1:5500")
        for _ in range(5):
            chain = self.client.get(f"/api/forensics/cases/{case_id}/chain", headers=headers)
            self.assertEqual(chain.status_code, 200, chain.text)
            self.assertTrue(chain.json()["verification"]["valid"])

        with self.Session() as session:
            events = (
                session.query(ChainOfCustodyEvent)
                .filter(ChainOfCustodyEvent.chain_key == f"case:{case_id}")
                .order_by(ChainOfCustodyEvent.sequence_no.asc())
                .all()
            )
        self.assertEqual([event.sequence_no for event in events], list(range(1, 11)))
        self.assertEqual(sum(event.action == "EVIDENCE_LIST_VIEWED" for event in events), 5)
        self.assertEqual(sum(event.action == "CHAIN_VIEWED" for event in events), 5)
        for previous, current in zip(events, events[1:]):
            self.assertEqual(current.previous_event_hash, previous.event_hash)
        self.assertTrue(evidence_service.verify_custody_events(events)["valid"])

    def test_unexpected_forensic_error_is_safe_json_and_keeps_cors(self):
        token, user_id = self.register()
        case_id = self.make_case(user_id)
        with patch(
            "backend.app.api.forensics.append_custody_event",
            side_effect=RuntimeError("C:\\private\\evidence\\secret.bin"),
        ):
            with self.assertLogs("backend.app", level="ERROR") as captured:
                with TestClient(app, raise_server_exceptions=False) as client:
                    response = client.get(
                        f"/api/forensics/cases/{case_id}/evidence",
                        headers={
                            "Authorization": f"Bearer {token}",
                            "Origin": "http://127.0.0.1:5500",
                            "X-Request-ID": "forensic-test-request-1",
                        },
                    )
        self.assertEqual(response.status_code, 500)
        payload = response.json()
        self.assertEqual(payload["error"], "Internal server error")
        self.assertEqual(payload["request_id"], "forensic-test-request-1")
        self.assertEqual(response.headers.get("x-request-id"), "forensic-test-request-1")
        self.assertEqual(response.headers.get("access-control-allow-origin"), "http://127.0.0.1:5500")
        self.assertNotIn("C:\\private", response.text)
        self.assertIn("forensic-test-request-1", "\n".join(captured.output))

    def test_missing_tesseract_returns_service_unavailable_and_keeps_custody_valid(self):
        from PIL import Image

        token, user_id = self.register()
        case_id = self.make_case(user_id)
        image = io.BytesIO()
        Image.new("RGB", (4, 4), color=(245, 245, 245)).save(image, format="PNG")
        with patch(
            "backend.app.api.text.extract_text_from_image",
            side_effect=OCREngineUnavailable("Tesseract OCR is not installed."),
        ):
            response = self.client.post(
                "/api/text/analyze",
                headers={"Authorization": f"Bearer {token}"},
                data={"case_id": case_id},
                files={"file": ("screenshot.png", image.getvalue(), "image/png")},
            )
        self.assertEqual(response.status_code, 503, response.text)
        self.assertIn("Tesseract", response.json()["detail"])
        chain = self.client.get(
            f"/api/forensics/cases/{case_id}/chain",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(chain.status_code, 200, chain.text)
        self.assertTrue(chain.json()["verification"]["valid"])

    def test_logout_revokes_bearer_token_server_side(self):
        token, _user_id = self.register()
        headers = {"Authorization": f"Bearer {token}"}
        self.assertEqual(self.client.get("/api/cases", headers=headers).status_code, 200)
        logout = self.client.post("/auth/logout", headers=headers)
        self.assertEqual(logout.status_code, 200, logout.text)
        rejected = self.client.get("/api/cases", headers=headers)
        self.assertEqual(rejected.status_code, 401)

    def test_internal_url_exception_does_not_leak_to_client(self):
        token, _user_id = self.register()
        headers = {"Authorization": f"Bearer {token}"}
        with self.assertLogs("backend.app.api.url", level="ERROR") as captured:
            with patch("backend.app.api.url.analyze_url", side_effect=RuntimeError(r"C:\private\evidence\internal.dat")):
                response = self.client.post("/api/url/analyze", headers=headers, json={"url": "https://example.test"})
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("C:\\private", response.text)
        self.assertIn("could not be completed", response.json()["detail"])
        self.assertIn("C:\\private", "\n".join(captured.output))

    def test_case_fusion_preserves_scores_without_combined_score(self):
        token, user_id = self.register()
        case_id = self.make_case(user_id)
        session = self.Session()
        try:
            session.add(Analysis(
                case_id=case_id,
                analysis_type="IMAGE",
                filename="image.png",
                risk_score=91.0,
                risk_level="HIGH",
                result_json='{"risk_score":91.0,"prediction":"FAKE"}',
            ))
            session.commit()
        finally:
            session.close()
        response = self.client.post(
            f"/api/fusion/case/{case_id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()["fusion_report"]
        self.assertIsNone(result["combined_suspicion_score"])
        self.assertEqual(result["modality_results"][0]["model_output"]["risk_score"], 91.0)

    def test_analysis_artifact_access_requires_case_ownership(self):
        token, user_id = self.register()
        case_id = self.make_case(user_id)
        storage_dir_original = main_module.STORAGE_DIR
        storage_root = Path(self.tempdir.name) / "storage"
        main_module.STORAGE_DIR = storage_root
        self.addCleanup(setattr, main_module, "STORAGE_DIR", storage_dir_original)
        source = Path(self.tempdir.name) / "source.dat"
        source.write_bytes(b"evidence artifact access")
        session = self.Session()
        try:
            case = session.query(Case).filter(Case.id == case_id).first()
            user = session.query(User).filter(User.id == user_id).first()
            evidence = evidence_service.acquire_file_evidence(
                session,
                user=user,
                case=case,
                modality="IMAGE",
                filename="source.png",
                mime_type="image/png",
                source_path=source,
            )
            evidence_sha = evidence.sha256
        finally:
            session.close()
        artifact = storage_root / "forensics" / evidence_sha / "heatmap.png"
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_bytes(b"\x89PNG\r\n\x1a\nfixture visual")
        path = f"/storage/forensics/{evidence_sha}/heatmap.png"
        response = self.client.get(path, headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.content, artifact.read_bytes())
        unauthenticated = self.client.get(path, headers={"Origin": "http://127.0.0.1:5500"})
        self.assertEqual(unauthenticated.status_code, 401)
        self.assertEqual(unauthenticated.headers.get("access-control-allow-origin"), "http://127.0.0.1:5500")
        missing = self.client.get(
            f"/storage/forensics/{evidence_sha}/missing.jpg",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(missing.status_code, 404, missing.text)
        other_token, _ = self.register("other_examiner", "other@example.com")
        foreign = self.client.get(path, headers={"Authorization": f"Bearer {other_token}"})
        self.assertEqual(foreign.status_code, 404, foreign.text)

    def test_case_team_permissions_separate_review_from_analysis(self):
        owner_token, owner_id = self.register("case_owner", "owner@example.com")
        analyst_token, _analyst_id = self.register("team_analyst", "team.analyst@example.com")
        reviewer_token, _reviewer_id = self.register("team_reviewer", "team.reviewer@example.com")
        case_id = self.make_case(owner_id)
        owner_headers = {"Authorization": f"Bearer {owner_token}"}
        analyst_headers = {"Authorization": f"Bearer {analyst_token}"}
        reviewer_headers = {"Authorization": f"Bearer {reviewer_token}"}

        added = self.client.put(
            f"/api/cases/{case_id}/members",
            headers=owner_headers,
            json={"email": "team.analyst@example.com", "permission": "analyst"},
        )
        self.assertEqual(added.status_code, 200, added.text)
        listed = self.client.get("/api/cases", headers=analyst_headers)
        self.assertIn(case_id, {row["id"] for row in listed.json()["cases"]})
        self.assertEqual(self.client.get(f"/api/cases/{case_id}", headers=analyst_headers).status_code, 200)

        attached = self.client.post(
            "/api/reports/attach",
            headers=analyst_headers,
            json={"case_id": case_id, "analysis_type": "URL", "filename": "domain-check"},
        )
        self.assertEqual(attached.status_code, 200, attached.text)
        self.assertEqual(
            self.client.patch(
                f"/api/cases/{case_id}",
                headers=analyst_headers,
                json={"title": "Team member cannot rename case"},
            ).status_code,
            403,
        )

        added_reviewer = self.client.put(
            f"/api/cases/{case_id}/members",
            headers=owner_headers,
            json={"email": "team.reviewer@example.com", "permission": "reviewer"},
        )
        self.assertEqual(added_reviewer.status_code, 200, added_reviewer.text)
        self.assertEqual(self.client.get(f"/api/cases/{case_id}", headers=reviewer_headers).status_code, 200)
        denied_write = self.client.post(
            "/api/reports/attach",
            headers=reviewer_headers,
            json={"case_id": case_id, "analysis_type": "URL", "filename": "reviewer-write"},
        )
        self.assertEqual(denied_write.status_code, 404, denied_write.text)

        member_list = self.client.get(f"/api/cases/{case_id}/members", headers=owner_headers)
        self.assertEqual(member_list.status_code, 200, member_list.text)
        self.assertEqual(len(member_list.json()["members"]), 2)

    def test_supported_upload_routes_preserve_case_linked_evidence(self):
        from PIL import Image

        token, user_id = self.register()
        case_id = self.make_case(user_id)
        headers = {"Authorization": f"Bearer {token}"}
        temp_root = Path(self.tempdir.name) / "derived"
        png = io.BytesIO()
        Image.new("RGB", (4, 4), color=(220, 40, 40)).save(png, format="PNG")
        png_bytes = png.getvalue()

        with patch.multiple(
            "backend.app.api.analysis",
            run_image_forensics=DEFAULT,
            detect_faces=DEFAULT,
            generate_face_detection_visual=DEFAULT,
            extract_face_landmarks=DEFAULT,
            analyze_facial_geometry=DEFAULT,
            analyze_facial_symmetry=DEFAULT,
            analyze_landmark_displacement=DEFAULT,
            analyze_facial_texture=DEFAULT,
            analyze_facial_artifacts=DEFAULT,
            generate_face_landmark_visual=DEFAULT,
            generate_forensic_visuals=DEFAULT,
            run_deepfake_classification=DEFAULT,
            run_gradcam=DEFAULT,
            build_evidence_fusion=DEFAULT,
        ) as image_mocks:
            for name in (
                "run_image_forensics", "analyze_facial_geometry", "analyze_facial_symmetry",
                "analyze_landmark_displacement", "analyze_facial_texture", "analyze_facial_artifacts",
                "generate_forensic_visuals", "run_gradcam", "build_evidence_fusion",
            ):
                image_mocks[name].return_value = {}
            image_mocks["detect_faces"].return_value = {"face_count": 0, "faces": []}
            image_mocks["extract_face_landmarks"].return_value = {"faces": []}
            image_mocks["run_deepfake_classification"].return_value = {
                "prediction": "fake",
                "fake_probability": 0.91,
                "real_probability": 0.09,
                "status": "READY",
            }
            with patch("backend.app.api.analysis.FORENSICS_DIR", temp_root / "image"):
                response = self.client.post(
                    "/api/analysis/upload",
                    headers=headers,
                    data={"case_id": case_id},
                    files={"file": ("fixture.png", png_bytes, "image/png")},
                )
        self.assertEqual(response.status_code, 200, response.text)
        image_result = response.json()["forensic_result"]
        self.assertEqual(image_result["integrity"]["status"], "VERIFIED")
        self.assertEqual(image_result["model_output"]["raw_model_probability"], 0.91)
        self.assertIsNone(image_result["model_output"]["calibrated_probability"])
        self.assertIsNone(response.json()["report"]["risk"]["confidence"])
        self.assertEqual(response.json()["report"]["risk"]["raw_model_score"], 0.91)
        with self.Session() as session:
            image_analysis = session.query(Analysis).filter(Analysis.id == response.json()["analysis_id"]).one()
            self.assertIsNone(image_analysis.risk_score)
            self.assertEqual(image_analysis.risk_level, "NOT_CALIBRATED")

        with patch("backend.app.api.provenance.analyze_provenance", return_value={
            "file": {"sha256": "source-hash"}, "metadata": {}, "provenance_assessment": {"risk_level": "LOW"},
        }):
            response = self.client.post(
                "/api/provenance/analyze", headers=headers, data={"case_id": case_id},
                files={"file": ("source.png", png_bytes, "image/png")},
            )
        self.assertEqual(response.status_code, 200, response.text)

        with patch("backend.app.api.text.extract_text_from_image", return_value={"text": "Example text", "confidence": None}), \
             patch("backend.app.api.text.extract_entities", return_value={"urls": [], "emails": [], "phone_numbers": []}), \
             patch("backend.app.api.text.assess_text_risk", return_value={"prediction": "NOT_REPORTED", "risk_score": None, "indicators": []}):
            response = self.client.post(
                "/api/text/analyze", headers=headers, data={"case_id": case_id},
                files={"file": ("screenshot.png", png_bytes, "image/png")},
            )
        self.assertEqual(response.status_code, 200, response.text)

        audio = io.BytesIO()
        with wave.open(audio, "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(8000)
            output.writeframes(b"\x00\x00" * 800)
        with patch("backend.app.api.audio.extract_audio_features", return_value={}), \
             patch("backend.app.api.audio.generate_audio_visualizations", return_value={}), \
             patch("backend.app.api.audio.classify_audio", return_value={"prediction": "FAKE", "fake_probability": 0.91}), \
             patch("backend.app.api.audio.AUDIO_FORENSICS_DIR", temp_root / "audio"):
            response = self.client.post(
                "/api/audio/upload", headers=headers, data={"case_id": case_id},
                files={"file": ("fixture.wav", audio.getvalue(), "audio/wav")},
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(response.json()["risk_score"])
        self.assertEqual(response.json()["risk_level"], "NOT_CALIBRATED")

        apk_bytes_io = io.BytesIO()
        with zipfile.ZipFile(apk_bytes_io, "w") as archive:
            archive.writestr("AndroidManifest.xml", b"fixture manifest")
            archive.writestr("classes.dex", b"fixture dex")
        with patch("backend.app.api.apk.analyze_apk", return_value={"risk": {"prediction": "NOT_REPORTED"}}):
            response = self.client.post(
                "/api/apk/upload", headers=headers, data={"case_id": case_id},
                files={"file": ("fixture.apk", apk_bytes_io.getvalue(), "application/vnd.android.package-archive")},
            )
        self.assertEqual(response.status_code, 200, response.text)

        with patch("backend.app.api.video.run_video_detection", return_value={"frames": [], "temporal_analysis": {"mean_fake_probability": 0.91}}), \
             patch("backend.app.api.video.VIDEO_FORENSICS_DIR", temp_root / "video"):
            response = self.client.post(
                "/api/video/upload", headers=headers, data={"case_id": case_id},
                files={"file": ("fixture.webm", b"\x1a\x45\xdf\xa3fixture", "video/webm")},
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(response.json()["risk_score"])
        self.assertEqual(response.json()["risk_level"], "NOT_CALIBRATED")

        response = self.client.post(
            "/api/url/analyze", headers=headers,
            json={"url": "https://example.com/account", "case_id": case_id},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["forensic_result"]["integrity"]["status"], "VERIFIED")
        self.assertIsNone(response.json()["ai_classification"]["confidence"])
        self.assertEqual(response.json()["forensic_result"]["confidence"]["calibration_status"], "NOT_APPLICABLE")
        self.assertTrue(response.json()["forensic_result"]["supporting_indicators"])

        evidence = self.client.get(f"/api/forensics/cases/{case_id}/evidence", headers=headers)
        self.assertEqual(evidence.status_code, 200, evidence.text)
        records = evidence.json()["evidence"]
        self.assertEqual(len(records), 7)
        self.assertEqual({record["modality"] for record in records}, {"IMAGE", "PROVENANCE", "TEXT", "AUDIO", "APK", "VIDEO", "URL"})
        self.assertTrue(all(record["analysis_id"] for record in records))
        chain = self.client.get(f"/api/forensics/cases/{case_id}/chain/verify", headers=headers)
        self.assertEqual(chain.status_code, 200, chain.text)
        self.assertTrue(chain.json()["verification"]["valid"])

    def test_calibration_status_is_authenticated_and_modality_specific(self):
        self.assertEqual(self.client.get("/api/calibration/status").status_code, 401)
        token, _ = self.register()
        expected_image_status = {
            "status": "NOT_CONFIGURED",
            "method": "temperature_scaling",
            "model_identifier": "DeepGuard ResNet-18 image classifier",
            "model_version": "NOT_REPORTED",
            "checkpoint_sha256": "a" * 64,
            "artifact_compatible": False,
            "evaluation_complete": False,
            "temperature": None,
            "calibration_sample_count": None,
            "evaluation_sample_count": None,
            "metrics": None,
            "reason": "No image calibration artifact is configured for the active checkpoint.",
            "next_action": "Prepare rights-reviewed, source-disjoint training, calibration, and evaluation manifests, then run the calibration CLI.",
        }
        classifier = SimpleNamespace(
            model_status="READY",
            model_name="ResNet18",
            model_identifier="DeepGuard ResNet-18 image classifier",
            model_version="NOT_REPORTED",
            checkpoint_sha256="a" * 64,
            preprocessing_version="rgb-resize-224-imagenet-normalize-v1",
            class_names=["fake", "real"],
            calibration_status=lambda: dict(expected_image_status),
        )
        with patch("backend.app.api.calibration._get_classifier", return_value=classifier):
            response = self.client.get("/api/calibration/status", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["modalities"]["IMAGE"]["status"], "NOT_CONFIGURED")
        self.assertEqual(body["modalities"]["IMAGE"]["checkpoint_sha256"], "a" * 64)
        self.assertEqual(body["modalities"]["VIDEO"]["status"], "INSUFFICIENT_DATA")
        self.assertIn("Correlated frames", body["modalities"]["VIDEO"]["reason"])
        self.assertEqual(body["modalities"]["AUDIO"]["status"], "INSUFFICIENT_DATA")
        self.assertEqual(body["modalities"]["URL"]["status"], "NOT_APPLICABLE")
        self.assertEqual(body["modalities"]["APK"]["status"], "NOT_APPLICABLE")
        self.assertEqual(body["modalities"]["TEXT"]["status"], "NOT_APPLICABLE")
        self.assertEqual(body["modalities"]["PROVENANCE"]["status"], "NOT_APPLICABLE")
        self.assertEqual(body["modalities"]["CASE_FUSION"]["status"], "INSUFFICIENT_DATA")
        self.assertNotIn("path", json.dumps(body).lower())

    def test_live_video_websocket_authenticates_and_returns_uncalibrated_screening(self):
        token, _ = self.register()
        headers = {"origin": "http://127.0.0.1:5500"}
        result = {
            "signal": "inconclusive",
            "fake_probability": 0.51,
            "face_count": 1,
            "calibrated": False,
        }
        with (
            patch("backend.app.api.video.SessionLocal", self.Session),
            patch("backend.app.api.video.classify_live_jpeg_frame", return_value=result),
        ):
            with self.client.websocket_connect("/api/video/live/ws", headers=headers) as websocket:
                websocket.send_json({"type": "auth", "token": token})
                ready = websocket.receive_json()
                self.assertEqual(ready["type"], "ready")
                self.assertFalse(ready["calibrated"])
                self.assertFalse(ready["video_retained"])
                websocket.send_bytes(b"test-frame")
                screened = websocket.receive_json()
                self.assertEqual(screened["type"], "result")
                self.assertEqual(screened["signal"], "inconclusive")
                self.assertFalse(screened["calibrated"])
                websocket.send_json({"type": "stop"})

    def test_case_package_excludes_originals_by_default_and_verifies_opt_in_bytes(self):
        token, user_id = self.register()
        case_id = self.make_case(user_id)
        source = Path(self.tempdir.name) / "original.bin"
        original_bytes = b"preserved evidence fixture\x00\x01"
        source.write_bytes(original_bytes)
        with self.Session() as session:
            user = session.query(User).filter(User.id == user_id).first()
            case = session.query(Case).filter(Case.id == case_id).first()
            evidence_service.acquire_file_evidence(
                session,
                user=user,
                case=case,
                modality="IMAGE",
                filename="original.bin",
                mime_type="application/octet-stream",
                source_path=source,
            )

        headers = {"Authorization": f"Bearer {token}"}
        excluded = self.client.get(f"/api/forensics/cases/{case_id}/export.zip", headers=headers)
        self.assertEqual(excluded.status_code, 200, excluded.text)
        with zipfile.ZipFile(io.BytesIO(excluded.content)) as archive:
            names = set(archive.namelist())
            self.assertFalse(any(name.startswith("originals/") for name in names))
            evidence = json.loads(archive.read("evidence/manifest.json"))
            self.assertEqual(evidence[0]["included_original_path"], None)

        included = self.client.get(
            f"/api/forensics/cases/{case_id}/export.zip?include_originals=true",
            headers=headers,
        )
        self.assertEqual(included.status_code, 200, included.text)
        with zipfile.ZipFile(io.BytesIO(included.content)) as archive:
            original_path = next(name for name in archive.namelist() if name.startswith("originals/"))
            self.assertEqual(archive.read(original_path), original_bytes)
            manifest = json.loads(archive.read("bundle_manifest.json"))
            original_entry = next(entry for entry in manifest["entries"] if entry["path"] == original_path)
            self.assertEqual(original_entry["sha256"], hashlib.sha256(original_bytes).hexdigest())


if __name__ == "__main__":
    unittest.main()
