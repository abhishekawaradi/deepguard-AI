from __future__ import annotations

import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database.database import Base, engine as app_engine, get_db
from backend.app.main import app
from backend.app.services import automation_orchestrator, evidence_service, report_service


def _fake_image_bytes(color=(30, 80, 160), size=(192, 192), fmt="PNG") -> bytes:
    img = Image.new("RGB", size, color=(240, 242, 245))
    draw = ImageDraw.Draw(img)
    draw.rectangle((20, 20, size[0] - 30, size[1] - 30), fill=color)
    draw.ellipse((50, 50, size[0] - 50, size[1] - 50), fill=(220, 160, 40))
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


class AutomationApiTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        app_engine.dispose()
        super().tearDownClass()

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        vault = Path(self.tempdir.name) / "vault"
        storage = Path(self.tempdir.name) / "storage"
        storage.mkdir(parents=True, exist_ok=True)

        self.orig_ev = evidence_service.EVIDENCE_VAULT
        self.orig_rep = report_service.EVIDENCE_VAULT
        self.orig_auto_ev = automation_orchestrator.EVIDENCE_VAULT
        self.orig_auto_storage = automation_orchestrator.STORAGE_DIR
        evidence_service.EVIDENCE_VAULT = vault
        report_service.EVIDENCE_VAULT = vault
        automation_orchestrator.EVIDENCE_VAULT = vault
        automation_orchestrator.STORAGE_DIR = storage

        self.addCleanup(setattr, evidence_service, "EVIDENCE_VAULT", self.orig_ev)
        self.addCleanup(setattr, report_service, "EVIDENCE_VAULT", self.orig_rep)
        self.addCleanup(setattr, automation_orchestrator, "EVIDENCE_VAULT", self.orig_auto_ev)
        self.addCleanup(setattr, automation_orchestrator, "STORAGE_DIR", self.orig_auto_storage)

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
        self.patch_session = patch.object(automation_orchestrator, "SessionLocal", self.Session)
        self.patch_session.start()
        self.addCleanup(self.patch_session.stop)

        self.client = TestClient(app, client=(f"test-{id(self)}", 50000))
        self.addCleanup(self.client.close)

    def register(self, username="auto_analyst", email="auto@example.com", password="auto-password-123"):
        resp = self.client.post("/auth/register", json={"username": username, "email": email, "password": password})
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()["access_token"], resp.json()["user_id"]

    @patch.object(automation_orchestrator, "run_deepfake_classification", return_value={"prediction": "FAKE", "fake_probability": 0.78, "model_status": "STUB"})
    @patch.object(automation_orchestrator, "run_gradcam", return_value={"status": "STUB"})
    def test_autonomous_triage_zip_bundle_cross_case_phash_and_access_control(self, _mock_gc, _mock_clf):
        token1, _ = self.register("auto_one", "auto1@example.com")
        token2, _ = self.register("auto_two", "auto2@example.com")
        headers1 = {"Authorization": f"Bearer {token1}"}
        headers2 = {"Authorization": f"Bearer {token2}"}

        # Bundle an image + scam text note inside a ZIP archive.
        zip_buf = io.BytesIO()
        png_bytes = _fake_image_bytes()
        with zipfile.ZipFile(zip_buf, "w") as zf:
            zf.writestr("lure_banner.png", png_bytes)
            zf.writestr("alert.txt", "URGENT: Verify PayPal at https://paypa1-verify-secure.xyz/login with OTP.")
        zip_buf.seek(0)

        resp1 = self.client.post(
            "/api/automation/triage",
            headers=headers1,
            files=[("files", ("suspicious_bundle.zip", zip_buf.getvalue(), "application/zip"))],
            data={"auto_create_case": "true", "run_async": "false"},
        )
        self.assertEqual(resp1.status_code, 202, resp1.text)
        job1 = resp1.json()["job"]
        self.assertEqual(job1["status"], "COMPLETED")
        self.assertEqual(job1["progress_pct"], 100)
        self.assertIsNotNone(job1["case_id"])
        self.assertEqual(job1["playbook"]["priority_band"], "HIGH_PRIORITY_TRIAGE")
        self.assertIn("paypal", job1["ioc_graph"]["threat_intelligence"]["spoofed_brands"])
        self.assertGreaterEqual(job1["ioc_graph"]["summary"]["node_count"], 4)

        # Second triage with a resized JPEG version of the same image should trigger cross-case pHash match!
        img = Image.open(io.BytesIO(png_bytes)).resize((140, 140), Image.Resampling.BILINEAR)
        jpg_buf = io.BytesIO()
        img.save(jpg_buf, format="JPEG", quality=75)
        resp2 = self.client.post(
            "/api/automation/triage",
            headers=headers1,
            files=[("files", ("reencoded_copy.jpg", jpg_buf.getvalue(), "image/jpeg"))],
            data={"auto_create_case": "true", "run_async": "false"},
        )
        self.assertEqual(resp2.status_code, 202, resp2.text)
        job2 = resp2.json()["job"]
        self.assertEqual(job2["status"], "COMPLETED")
        self.assertGreaterEqual(job2["ioc_graph"]["summary"]["cross_case_match_count"], 1)

        # Owner-scoped job access control
        forbidden_job = self.client.get(f"/api/automation/jobs/{job1['job_id']}", headers=headers2)
        self.assertEqual(forbidden_job.status_code, 404)

        # Knowledge graph endpoint for the auto-created case
        graph_resp = self.client.get(f"/api/automation/graph/case/{job1['case_id']}", headers=headers1)
        self.assertEqual(graph_resp.status_code, 200, graph_resp.text)
        self.assertGreaterEqual(graph_resp.json()["graph"]["summary"]["node_count"], 4)

    @patch.object(automation_orchestrator, "run_deepfake_classification", return_value={"prediction": "REAL", "fake_probability": 0.25, "model_status": "STUB"})
    @patch.object(automation_orchestrator, "run_gradcam", return_value={"status": "STUB"})
    def test_demo_seed_and_benchmark_lab(self, _mock_gc, _mock_clf):
        token, _ = self.register("demo_analyst", "demo@example.com")
        headers = {"Authorization": f"Bearer {token}"}

        demo = self.client.post("/api/automation/demo/seed?run_async=false", headers=headers)
        self.assertEqual(demo.status_code, 201, demo.text)
        job = demo.json()["job"]
        self.assertEqual(job["status"], "COMPLETED")
        self.assertIn("Automated Forensic Verdict", job["brief_markdown"])

        jobs_list = self.client.get("/api/automation/jobs", headers=headers)
        self.assertEqual(jobs_list.status_code, 200)
        self.assertEqual(jobs_list.json()["telemetry"]["total_jobs"], 1)

        lab = self.client.get("/api/automation/lab/benchmark", headers=headers)
        self.assertEqual(lab.status_code, 200, lab.text)
        payload = lab.json()
        self.assertIn("image_model", payload)
        self.assertIn("audio_model", payload)
        self.assertGreaterEqual(len(payload["forensic_layers"]), 4)


if __name__ == "__main__":
    unittest.main()
