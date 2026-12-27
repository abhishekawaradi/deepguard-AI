from __future__ import annotations

import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database.database import Base, engine as app_engine, get_db
from backend.app.main import app
from backend.app.services import evidence_service, report_service


class LiveShieldApiTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        app_engine.dispose()
        super().tearDownClass()

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        vault = Path(self.tempdir.name) / "vault"
        old_evidence_vault = evidence_service.EVIDENCE_VAULT
        old_report_vault = report_service.EVIDENCE_VAULT
        evidence_service.EVIDENCE_VAULT = vault
        report_service.EVIDENCE_VAULT = vault
        self.addCleanup(setattr, evidence_service, "EVIDENCE_VAULT", old_evidence_vault)
        self.addCleanup(setattr, report_service, "EVIDENCE_VAULT", old_report_vault)
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True)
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
        self.client = TestClient(app, client=(f"liveshield-{id(self)}", 55000))
        self.addCleanup(self.client.close)

    def login(self, name="live_examiner"):
        registration = self.client.post("/auth/register", json={
            "username": name,
            "email": f"{name}@example.com",
            "password": "LiveShield-test-password-123",
        })
        self.assertEqual(registration.status_code, 200, registration.text)
        response = self.client.post("/auth/login", json={"username": name, "password": "LiveShield-test-password-123"})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["access_token"]

    def start(self, headers, *, case_id=None, audio=True, video=True, source="browser_share"):
        return self.client.post("/api/liveshield/session/start", headers=headers, json={
            "case_id": case_id,
            "capture_source": source,
            "audio_enabled": audio,
            "video_enabled": video,
            "user_authorized": True,
            "processing_disclosure_acknowledged": True,
            "browser_capture_granted": source != "uploaded_recording",
        })

    def test_start_requires_consent_and_stop_exports_verifiable_timeline(self):
        token = self.login()
        headers = {"Authorization": f"Bearer {token}"}
        missing_consent = self.client.post("/api/liveshield/session/start", headers=headers, json={
            "capture_source": "browser_share", "audio_enabled": True, "video_enabled": True,
            "user_authorized": False, "processing_disclosure_acknowledged": True, "browser_capture_granted": True,
        })
        self.assertEqual(missing_consent.status_code, 422)

        created = self.start(headers)
        self.assertEqual(created.status_code, 201, created.text)
        session_id = created.json()["session"]["session_id"]
        self.assertEqual(created.json()["session"]["status"], "ACTIVE")
        self.assertFalse(created.json()["session"]["consent"]["raw_audio_video_retained"])
        duplicate = self.start(headers)
        self.assertEqual(duplicate.status_code, 409)

        stopped = self.client.post(f"/api/liveshield/session/{session_id}/stop", headers=headers)
        self.assertEqual(stopped.status_code, 200, stopped.text)
        self.assertEqual(stopped.json()["session"]["status"], "STOPPED")
        review = self.client.post(
            f"/api/liveshield/session/{session_id}/review",
            headers=headers,
            json={"decision": "inconclusive", "note": "Only sampled frames were available; no authenticity conclusion."},
        )
        self.assertEqual(review.status_code, 201, review.text)
        events = self.client.get(f"/api/liveshield/session/{session_id}/events", headers=headers)
        self.assertEqual(events.status_code, 200, events.text)
        self.assertEqual(events.json()["integrity"]["status"], "VERIFIED")
        self.assertEqual([event["event_type"] for event in events.json()["events"]], ["session_started", "session_stopped", "examiner_review"])
        report = self.client.get(f"/api/liveshield/session/{session_id}/report", headers=headers)
        self.assertEqual(report.status_code, 200, report.text)
        self.assertFalse(report.json()["raw_audio_video_included"])
        self.assertTrue(any("lip-sync" in item for item in report.json()["limitations"]))

    def test_sessions_are_owner_scoped(self):
        owner_token = self.login("liveshield_owner")
        owner_headers = {"Authorization": f"Bearer {owner_token}"}
        created = self.start(owner_headers, audio=False, video=True)
        self.assertEqual(created.status_code, 201, created.text)
        session_id = created.json()["session"]["session_id"]
        other_token = self.login("liveshield_other")
        other_headers = {"Authorization": f"Bearer {other_token}"}
        self.assertEqual(self.client.get(f"/api/liveshield/session/{session_id}/status", headers=other_headers).status_code, 404)
        self.client.post(f"/api/liveshield/session/{session_id}/stop", headers=owner_headers)

    def test_live_websocket_results_are_stored_by_backend_not_client(self):
        token = self.login("liveshield_stream")
        headers = {"Authorization": f"Bearer {token}"}
        created = self.start(headers)
        self.assertEqual(created.status_code, 201, created.text)
        session_id = created.json()["session"]["session_id"]
        ws_headers = {"origin": "http://127.0.0.1:5500"}
        audio_result = {"signal": "possible_synthetic", "prediction": "fake", "fake_probability": 0.9, "duration_seconds": 4.0, "calibrated": False, "processing_latency_ms": 2.0, "model": "TestAudioModel", "model_version": "test"}
        video_result = {"signal": "inconclusive", "fake_probability": 0.4, "face_count": 1, "calibrated": False, "processing_latency_ms": 3.0}
        with (
            patch("backend.app.api.audio.SessionLocal", self.Session),
            patch("backend.app.api.audio.classify_pcm_window", return_value=audio_result),
            patch("backend.app.api.video.SessionLocal", self.Session),
            patch("backend.app.api.video.classify_live_jpeg_frame", return_value=video_result),
        ):
            with self.client.websocket_connect("/api/audio/live/ws", headers=ws_headers) as audio_ws:
                audio_ws.send_json({"type": "auth", "token": token, "session_id": session_id})
                self.assertEqual(audio_ws.receive_json()["type"], "ready")
                chunk = struct.pack("<h", 1_200) * 16_000
                for _ in range(8):
                    audio_ws.send_bytes(chunk)
                audio_results = [audio_ws.receive_json() for _ in range(3)]
                self.assertTrue(all(result["type"] == "result" for result in audio_results))
                self.assertNotIn("alert_event_id", audio_results[0])
                self.assertIn("alert_event_id", audio_results[1])
                self.assertNotIn("alert_event_id", audio_results[2])
                self.assertEqual([event["event_type"] for event in audio_results[1]["session_events"]], ["analysis_result", "alert_created"])
                audio_ws.send_json({"type": "stop"})
            with self.client.websocket_connect("/api/video/live/ws", headers=ws_headers) as video_ws:
                video_ws.send_json({"type": "auth", "token": token, "session_id": session_id})
                self.assertEqual(video_ws.receive_json()["type"], "ready")
                video_ws.send_json({"type": "frame_meta", "captured_at_ms": 1_800_000_000_000, "dropped_frames": 2})
                video_ws.send_bytes(b"\xff\xd8\xffsynthetic-test-frame")
                frame_result = video_ws.receive_json()
                self.assertEqual(frame_result["type"], "result")
                self.assertGreaterEqual(frame_result["processing_latency_ms"], 0)
                self.assertEqual(frame_result["session_events"][0]["payload"]["client_reported_dropped_frames"], 2)
                video_ws.send_json({"type": "stop"})

        stored = self.client.get(f"/api/liveshield/session/{session_id}/events", headers=headers)
        self.assertEqual(stored.status_code, 200, stored.text)
        modalities = {event["modality"] for event in stored.json()["events"] if event["event_type"] == "analysis_result"}
        self.assertEqual(modalities, {"audio", "video"})
        self.assertTrue(all(event["integrity_valid"] for event in stored.json()["events"]))
        video_event = next(event for event in stored.json()["events"] if event["event_type"] == "analysis_result" and event["modality"] == "video")
        self.assertEqual(video_event["payload"]["client_reported_dropped_frames"], 2)
        self.assertEqual(video_event["payload"]["client_capture_timestamp_ms"], 1_800_000_000_000)
        alerts = [event for event in stored.json()["events"] if event["event_type"] == "alert_created"]
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["modality"], "audio")
        self.assertEqual(len(alerts[0]["payload"]["related_event_ids"]), 2)
        self.assertFalse(alerts[0]["payload"]["calibrated"])
        self.client.post(f"/api/liveshield/session/{session_id}/stop", headers=headers)


if __name__ == "__main__":
    unittest.main()
