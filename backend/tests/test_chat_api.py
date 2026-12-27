from __future__ import annotations

import asyncio
import io
import json
import tempfile
import unittest
import wave
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.database.database import Base, engine as app_engine, get_db
from backend.app.database.models import Analysis, AssistantMemory, Case, ChatConversation, ChatMessage, Evidence, User, utc_now
from backend.app.main import app, fastapi_app
from backend.app.services.chat_config import ChatSettings
from backend.app.services.chat_service import stream_assistant_response
from backend.app.services.chat_service import _build_instructions, _relevant_personal_memories
from backend.app.services.chat_tools import run_readonly_tool


class ChatApiTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        app_engine.dispose()
        super().tearDownClass()

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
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
        self.client = TestClient(app, client=(f"chat-test-{id(self)}", 51000))
        self.addCleanup(self.client.close)
        self.headers, self.user_id = self.register("chat_owner", "chat-owner@example.com")

    def register(self, username, email):
        response = self.client.post("/auth/register", json={
            "username": username,
            "email": email,
            "password": "forensic-chat-password-123",
        })
        self.assertEqual(response.status_code, 200, response.text)
        token = response.json()["access_token"]
        return {"Authorization": f"Bearer {token}"}, response.json()["user_id"]

    def make_case(self, owner_id: str, *, case_id="chat-case-1") -> str:
        with self.Session() as session:
            session.add(Case(
                id=case_id,
                case_number=f"DG-{case_id.upper()}",
                title="Chat evidence review",
                status="OPEN",
                priority="MEDIUM",
                owner_id=owner_id,
            ))
            session.commit()
        return case_id

    def make_evidence(self, owner_id: str, case_id: str | None = None, *, evidence_id="DG-EV-CHAT-1") -> str:
        with self.Session() as session:
            analysis = Analysis(
                id=f"analysis-{evidence_id}",
                case_id=case_id,
                analysis_type="IMAGE",
                filename="sample.png",
                sha256="a" * 64,
                prediction="SUSPICIOUS_INDICATORS",
                risk_score=None,
                risk_level="NOT_CALIBRATED",
                result_json=json.dumps({"observations": ["A stored test observation."], "private_path": "C:/private/image.png"}),
                created_at=utc_now(),
            )
            session.add(analysis)
            session.flush()
            session.add(Evidence(
                evidence_id=evidence_id,
                case_id=case_id,
                analysis_id=analysis.id,
                uploader_id=owner_id,
                modality="IMAGE",
                original_filename="sample.png",
                mime_type="image/png",
                extension=".png",
                size_bytes=123,
                sha256="a" * 64,
                acquired_at=utc_now(),
                analyzed_at=utc_now(),
                status="ANALYZED",
                original_relative_path="originals/private.png",
                working_relative_path="working/private.png",
                normalized_result_json=json.dumps({
                    "findings": [{"observation": "A stored test observation.", "effect": "SUPPORTING"}],
                    "calibration_status": "NOT_CONFIGURED",
                    "limitations": ["Prototype result; not legal proof."],
                }),
                created_at=utc_now(),
            ))
            session.commit()
        return evidence_id

    def test_create_list_search_load_rename_delete_and_owner_isolation(self):
        self.assertEqual(self.client.get("/api/chat/conversations").status_code, 401)
        created = self.client.post(
            "/api/chat/conversations",
            headers=self.headers,
            json={"title": "Incident review"},
        )
        self.assertEqual(created.status_code, 201, created.text)
        conversation_id = created.json()["id"]

        second_headers, _second_user = self.register("chat_reader", "chat-reader@example.com")
        self.assertEqual(self.client.get(f"/api/chat/conversations/{conversation_id}", headers=second_headers).status_code, 404)
        self.assertEqual(self.client.delete(f"/api/chat/conversations/{conversation_id}", headers=second_headers).status_code, 404)

        listed = self.client.get("/api/chat/conversations?q=incident", headers=self.headers)
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual([item["id"] for item in listed.json()["conversations"]], [conversation_id])
        self.assertEqual(self.client.get(f"/api/chat/conversations/{conversation_id}/messages", headers=self.headers).json(), [])

        renamed = self.client.patch(
            f"/api/chat/conversations/{conversation_id}",
            headers=self.headers,
            json={"title": "Reviewed suspicious upload"},
        )
        self.assertEqual(renamed.status_code, 200, renamed.text)
        self.assertEqual(renamed.json()["title"], "Reviewed suspicious upload")
        self.assertEqual(self.client.delete(f"/api/chat/conversations/{conversation_id}", headers=self.headers).status_code, 204)
        self.assertEqual(self.client.get(f"/api/chat/conversations/{conversation_id}", headers=self.headers).status_code, 404)

    def test_personal_memories_are_explicit_owner_scoped_editable_and_separate_from_cases(self):
        created = self.client.post("/api/chat/memories", headers=self.headers, json={
            "category": "project",
            "content": "The DeepGuard project uses a local model for private chat.",
        })
        self.assertEqual(created.status_code, 201, created.text)
        memory_id = created.json()["id"]

        second_headers, _ = self.register("memory_reader", "memory-reader@example.com")
        self.assertEqual(self.client.get("/api/chat/memories", headers=second_headers).json()["count"], 0)
        self.assertEqual(self.client.patch(
            f"/api/chat/memories/{memory_id}", headers=second_headers, json={"content": "stolen"}
        ).status_code, 404)
        self.assertEqual(self.client.delete(f"/api/chat/memories/{memory_id}", headers=second_headers).status_code, 404)

        updated = self.client.patch(f"/api/chat/memories/{memory_id}", headers=self.headers, json={
            "content": "The DeepGuard project uses a local model and keeps chat private.",
        })
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["content"], "The DeepGuard project uses a local model and keeps chat private.")
        with self.Session() as db:
            user = db.query(User).filter(User.id == self.user_id).one()
            rows = _relevant_personal_memories(db, user, "DeepGuard project local model", case_linked=False)
            self.assertEqual([row.id for row in rows], [memory_id])
            personal = ChatConversation(id="memory-personal", owner_id=self.user_id, case_id=None, title="Personal")
            investigator = ChatConversation(id="memory-case", owner_id=self.user_id, case_id="linked-case", title="Investigation")
            question = [{"role": "user", "content": "What do you remember about the DeepGuard project?"}]
            personal_prompt = _build_instructions(db, user, personal, question)
            case_prompt = _build_instructions(db, user, investigator, question)
            self.assertIn("keeps chat private", personal_prompt)
            self.assertNotIn("keeps chat private", case_prompt)

        secret = self.client.post("/api/chat/memories", headers=self.headers, json={
            "category": "preference", "content": "api_key=sk-12345678901234567890",
        })
        self.assertEqual(secret.status_code, 422)
        self.assertEqual(self.client.delete(f"/api/chat/memories/{memory_id}", headers=self.headers).status_code, 204)
        self.assertEqual(self.client.get("/api/chat/memories", headers=self.headers).json()["count"], 0)

    def test_local_voice_routes_require_auth_and_reject_invalid_audio(self):
        self.assertEqual(self.client.get("/api/chat/voice/status").status_code, 401)
        status_response = self.client.get("/api/chat/voice/status", headers=self.headers)
        self.assertEqual(status_response.status_code, 200, status_response.text)
        self.assertFalse(status_response.json()["cloud_fallback"])
        self.assertFalse(status_response.json()["audio_retained"])
        invalid = self.client.post(
            "/api/chat/voice/transcribe",
            headers=self.headers,
            files={"file": ("voice.wav", b"not a wav", "audio/wav")},
        )
        self.assertEqual(invalid.status_code, 400, invalid.text)

    def test_local_voice_routes_transcribe_audio_and_return_local_speech(self):
        audio_buffer = io.BytesIO()
        with wave.open(audio_buffer, "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(16000)
            audio.writeframes(b"\x00\x00" * 8000)
        audio_data = audio_buffer.getvalue()

        self.assertEqual(self.client.post(
            "/api/chat/voice/transcribe",
            files={"file": ("voice.wav", audio_data, "audio/wav")},
        ).status_code, 401)
        with patch("backend.app.api.chat.transcribe_local_wav", return_value="I need help reviewing this suspicious message.") as transcribe:
            transcript = self.client.post(
                "/api/chat/voice/transcribe",
                headers=self.headers,
                files={"file": ("voice.wav", audio_data, "audio/wav")},
            )
        self.assertEqual(transcript.status_code, 200, transcript.text)
        self.assertEqual(transcript.json(), {
            "transcript": "I need help reviewing this suspicious message.",
            "provider": "local-whisper.cpp",
            "audio_retained": False,
        })
        transcribe.assert_called_once_with(audio_data)

        self.assertEqual(self.client.post(
            "/api/chat/voice/speak", json={"text": "A local voice response."}
        ).status_code, 401)
        with patch("backend.app.api.chat.synthesize_local_speech", return_value=b"RIFF-local-speech") as synthesize:
            speech = self.client.post(
                "/api/chat/voice/speak",
                headers=self.headers,
                json={"text": "A local voice response."},
            )
        self.assertEqual(speech.status_code, 200, speech.text)
        self.assertEqual(speech.headers["content-type"], "audio/wav")
        self.assertEqual(speech.content, b"RIFF-local-speech")
        self.assertEqual(speech.headers["cache-control"], "no-store")
        synthesize.assert_called_once_with("A local voice response.")

    def test_project_tools_read_allowlisted_source_and_reject_secret_or_traversal_paths(self):
        with self.Session() as db:
            user = db.query(User).filter(User.id == self.user_id).one()
            conversation = ChatConversation(id="tool-read-conversation", owner_id=self.user_id, title="Code review")
            result = run_readonly_tool(
                "read_project_file",
                json.dumps({"path": "backend/app/services/chat_config.py"}),
                db=db,
                user=user,
                conversation=conversation,
                available_evidence_ids=set(),
            )
            self.assertEqual(result["status"], "success")
            self.assertIn("class ChatSettings", result["content"])
            for forbidden in ("../.env", ".env.example", "database/deepguard.db", "backend/../../.env"):
                blocked = run_readonly_tool(
                    "read_project_file",
                    json.dumps({"path": forbidden}),
                    db=db,
                    user=user,
                    conversation=conversation,
                    available_evidence_ids=set(),
                )
                self.assertEqual(blocked["status"], "unavailable", forbidden)

    def test_message_sse_events_are_persisted_and_openai_is_not_called_by_mock(self):
        created = self.client.post("/api/chat/conversations", headers=self.headers, json={})
        conversation_id = created.json()["id"]

        async def fake_stream(db, *, conversation, user, assistant_message, **_kwargs):
            assistant_message.content = "Stored findings remain inconclusive."
            assistant_message.status = "complete"
            db.commit()
            yield {"type": "status", "message": "Test provider connected."}
            yield {"type": "delta", "text": "Stored findings remain inconclusive."}
            yield {"type": "done", "message_id": assistant_message.id, "status": "complete"}

        with patch("backend.app.api.chat.stream_assistant_response", fake_stream):
            response = self.client.post(
                f"/api/chat/conversations/{conversation_id}/messages",
                headers=self.headers,
                json={"content": "Explain what the saved analysis can establish."},
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("text/event-stream", response.headers.get("content-type", ""))
        body = response.text
        self.assertLess(body.index("event: meta"), body.index("event: status"))
        self.assertLess(body.index("event: status"), body.index("event: delta"))
        self.assertLess(body.index("event: delta"), body.index("event: done"))

        conversation = self.client.get(f"/api/chat/conversations/{conversation_id}", headers=self.headers).json()
        self.assertEqual([item["role"] for item in conversation["messages"]], ["user", "assistant"])
        self.assertEqual(conversation["messages"][1]["status"], "complete")
        self.assertEqual(conversation["messages"][1]["content"], "Stored findings remain inconclusive.")

    def test_attachment_must_belong_to_linked_case_and_be_accessible(self):
        case_id = self.make_case(self.user_id)
        evidence_id = self.make_evidence(self.user_id, case_id)
        created = self.client.post(
            "/api/chat/conversations",
            headers=self.headers,
            json={"case_id": case_id},
        )
        conversation_id = created.json()["id"]
        other_evidence = self.make_evidence(self.user_id, None, evidence_id="DG-EV-UNLINKED")

        with patch("backend.app.api.chat.stream_assistant_response", new=self._complete_stream):
            denied = self.client.post(
                f"/api/chat/conversations/{conversation_id}/messages",
                headers=self.headers,
                json={"content": "Review this", "evidence_ids": [other_evidence]},
            )
        self.assertEqual(denied.status_code, 404)

        with patch("backend.app.api.chat.stream_assistant_response", new=self._complete_stream):
            allowed = self.client.post(
                f"/api/chat/conversations/{conversation_id}/messages",
                headers=self.headers,
                json={"content": "Review this evidence", "evidence_ids": [evidence_id]},
            )
        self.assertEqual(allowed.status_code, 200, allowed.text)
        loaded = self.client.get(f"/api/chat/conversations/{conversation_id}", headers=self.headers).json()
        self.assertEqual(loaded["messages"][0]["attachments"][0]["evidence_id"], evidence_id)

    async def _complete_stream(self, db, *, conversation, user, assistant_message, **_kwargs):
        assistant_message.content = "Evidence remains inconclusive."
        assistant_message.status = "complete"
        db.commit()
        yield {"type": "delta", "text": "Evidence remains inconclusive."}
        yield {"type": "done", "message_id": assistant_message.id, "status": "complete"}

    def test_forensic_tools_enforce_case_and_evidence_scope_and_return_real_records(self):
        case_id = self.make_case(self.user_id)
        evidence_id = self.make_evidence(self.user_id, case_id)
        with self.Session() as session:
            user = session.get(User, self.user_id)
            conversation = ChatConversation(
                id="tool-conversation",
                owner_id=self.user_id,
                case_id=case_id,
                title="Case evidence",
                created_at=utc_now(),
                updated_at=utc_now(),
            )
            session.add(conversation)
            session.commit()
            inventory = run_readonly_tool(
                "get_case_evidence",
                json.dumps({"case_id": case_id}),
                db=session,
                user=user,
                conversation=conversation,
                available_evidence_ids={evidence_id},
            )
            self.assertEqual(inventory["status"], "success")
            self.assertEqual(inventory["evidence"][0]["evidence_id"], evidence_id)
            analysis = run_readonly_tool(
                "get_evidence_analysis",
                json.dumps({"evidence_id": evidence_id}),
                db=session,
                user=user,
                conversation=conversation,
                available_evidence_ids={evidence_id},
            )
            self.assertEqual(analysis["record"]["analysis"]["prediction"], "SUSPICIOUS_INDICATORS")
            self.assertNotIn("private_path", json.dumps(analysis))
            blocked = run_readonly_tool(
                "get_evidence_analysis",
                json.dumps({"evidence_id": "DG-EV-OTHER"}),
                db=session,
                user=user,
                conversation=conversation,
                available_evidence_ids={evidence_id},
            )
            self.assertEqual(blocked["status"], "unavailable")
            invalid = run_readonly_tool(
                "get_evidence_analysis",
                json.dumps({"evidence_id": evidence_id, "sql": "select * from users"}),
                db=session,
                user=user,
                conversation=conversation,
                available_evidence_ids={evidence_id},
            )
            self.assertEqual(invalid["status"], "invalid_arguments")

    def test_provider_tool_selection_uses_stored_findings_and_streams_follow_up(self):
        case_id = self.make_case(self.user_id)
        evidence_id = self.make_evidence(self.user_id, case_id)
        calls = []

        class FakeProvider:
            def __init__(self, events):
                self.events = events

            async def stream_response(self, **kwargs):
                calls.append(kwargs)
                for event in self.events:
                    yield event

        providers = [
            FakeProvider([
                {
                    "type": "tool_call",
                    "name": "get_evidence_analysis",
                    "call_id": "call-evidence-1",
                    "arguments": json.dumps({"evidence_id": evidence_id}),
                    "item": {
                        "type": "function_call",
                        "id": "item-evidence-1",
                        "call_id": "call-evidence-1",
                        "name": "get_evidence_analysis",
                        "arguments": json.dumps({"evidence_id": evidence_id}),
                    },
                },
                {"type": "complete"},
            ]),
            FakeProvider([
                {"type": "delta", "text": "The stored output is a model prediction, not legal proof."},
                {"type": "complete"},
            ]),
        ]
        now = utc_now()
        settings = ChatSettings("openai", "test-model", "test-key", None, 10, 500, 10, 8000, 10)
        with self.Session() as session:
            user = session.get(User, self.user_id)
            conversation = ChatConversation(
                id="provider-conversation",
                owner_id=user.id,
                case_id=case_id,
                title="Analysis explanation",
                created_at=now,
                updated_at=now,
            )
            session.add(conversation)
            session.flush()
            session.add(ChatMessage(
                id="user-message-tool",
                conversation_id=conversation.id,
                role="user",
                content="What does this result say?",
                status="complete",
                attachments_json=json.dumps([{"evidence_id": evidence_id}]),
                tool_calls_json="[]",
                created_at=now,
                updated_at=now,
            ))
            assistant = ChatMessage(
                id="assistant-message-tool",
                conversation_id=conversation.id,
                role="assistant",
                content="",
                status="generating",
                attachments_json="[]",
                tool_calls_json="[]",
                created_at=now,
                updated_at=now,
            )
            session.add(assistant)
            session.commit()

            async def run():
                return [event async for event in stream_assistant_response(
                    session,
                    conversation=conversation,
                    user=user,
                    assistant_message=assistant,
                    provider_factory=lambda _settings: providers.pop(0),
                    settings=settings,
                )]

            events = asyncio.run(run())
            self.assertEqual(assistant.status, "complete")
            self.assertIn("model prediction", assistant.content)
            self.assertTrue(any(event["type"] == "tool_status" for event in events))
            self.assertEqual(len(calls), 2)
            self.assertTrue(any(item.get("type") == "function_call_output" for item in calls[1]["input_items"]))
            self.assertTrue(any(tool["name"] == "get_evidence_analysis" and tool["strict"] for tool in calls[0]["tools"]))

    def test_missing_provider_credentials_persist_failed_message_without_static_answer(self):
        created = self.client.post("/api/chat/conversations", headers=self.headers, json={})
        conversation_id = created.json()["id"]
        unconfigured = ChatSettings("openai", "test-model", "", None, 10, 500, 10, 8000, 10)

        with patch("backend.app.services.chat_service.get_chat_settings", return_value=unconfigured):
            response = self.client.post(
                f"/api/chat/conversations/{conversation_id}/messages",
                headers=self.headers,
                json={"content": "Is this fake?"},
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn('"code":"missing_credentials"', response.text)
        history = self.client.get(f"/api/chat/conversations/{conversation_id}", headers=self.headers).json()["messages"]
        self.assertEqual(history[-1]["status"], "failed")
        self.assertEqual(history[-1]["content"], "")

    def test_provider_diagnostics_are_authenticated_sanitized_and_only_probe_on_post(self):
        secret_settings = ChatSettings("openai", "test-model", "synthetic-secret", None, 10, 500, 10, 8000, 10)
        with patch("backend.app.api.chat.get_chat_settings", return_value=secret_settings):
            unauthenticated = self.client.get("/api/chat/diagnostics")
            self.assertEqual(unauthenticated.status_code, 401)

            status_response = self.client.get("/api/chat/diagnostics", headers=self.headers)
            self.assertEqual(status_response.status_code, 200, status_response.text)
            self.assertTrue(status_response.json()["configured"])
            self.assertFalse(status_response.json()["connectivity_checked"])
            self.assertNotIn("api_key", status_response.json())
            self.assertNotIn("synthetic-secret", status_response.text)

            calls = []

            async def fake_diagnose(settings, *, test_generation=False):
                calls.append((settings, test_generation))
                return {
                    "provider": "openai",
                    "model": "test-model",
                    "configured": True,
                    "external_provider": True,
                    "sdk_installed": True,
                    "connectivity_checked": True,
                    "connectivity": "available",
                    "model_available": True,
                    "test_generation_requested": test_generation,
                    "test_generation": "succeeded" if test_generation else "not_requested",
                    "error_code": None,
                    "message": "Provider connectivity and a small test generation both succeeded.",
                }

            with patch("backend.app.api.chat.diagnose_provider", new=fake_diagnose):
                checked = self.client.post(
                    "/api/chat/diagnostics/check",
                    headers=self.headers,
                    json={"test_generation": True},
                )
            self.assertEqual(checked.status_code, 200, checked.text)
            self.assertTrue(checked.json()["connectivity_checked"])
            self.assertEqual(checked.json()["test_generation"], "succeeded")
            self.assertEqual(calls, [(secret_settings, True)])

    def test_external_provider_requires_explicit_consent_and_records_it(self):
        created = self.client.post("/api/chat/conversations", headers=self.headers, json={})
        conversation_id = created.json()["id"]
        external = ChatSettings("openai", "test-model", "synthetic-secret", None, 10, 500, 10, 8000, 10)

        with patch("backend.app.api.chat.get_chat_settings", return_value=external):
            denied = self.client.post(
                f"/api/chat/conversations/{conversation_id}/messages",
                headers=self.headers,
                json={"content": "A private test message", "client_message_id": "consent-message-1"},
            )
            self.assertEqual(denied.status_code, 428, denied.text)

            with patch("backend.app.api.chat.stream_assistant_response", new=self._complete_stream):
                allowed = self.client.post(
                    f"/api/chat/conversations/{conversation_id}/messages",
                    headers=self.headers,
                    json={
                        "content": "A private test message",
                        "client_message_id": "consent-message-1",
                        "external_provider_consent": True,
                    },
                )
        self.assertEqual(allowed.status_code, 200, allowed.text)
        messages = self.client.get(f"/api/chat/conversations/{conversation_id}", headers=self.headers).json()["messages"]
        self.assertTrue(messages[0]["external_provider_consent"])
        self.assertEqual(messages[1]["reply_to_message_id"], messages[0]["id"])

    def test_repeated_client_message_id_replays_one_saved_turn_and_rejects_changed_content(self):
        created = self.client.post("/api/chat/conversations", headers=self.headers, json={})
        conversation_id = created.json()["id"]
        body = {"content": "Explain the saved result.", "client_message_id": "retry-message-1"}

        with patch("backend.app.api.chat.stream_assistant_response", new=self._complete_stream):
            first = self.client.post(
                f"/api/chat/conversations/{conversation_id}/messages",
                headers=self.headers,
                json=body,
            )
            replay = self.client.post(
                f"/api/chat/conversations/{conversation_id}/messages",
                headers=self.headers,
                json=body,
            )
            changed = self.client.post(
                f"/api/chat/conversations/{conversation_id}/messages",
                headers=self.headers,
                json={**body, "content": "A different message."},
            )

        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertIn('"replayed":true', replay.text)
        self.assertEqual(changed.status_code, 409, changed.text)
        messages = self.client.get(f"/api/chat/conversations/{conversation_id}", headers=self.headers).json()["messages"]
        self.assertEqual([message["role"] for message in messages], ["user", "assistant"])
        self.assertEqual(messages[1]["reply_to_message_id"], messages[0]["id"])

    def test_generated_openapi_contains_chat_and_existing_forensic_routes_and_schemas(self):
        schema = fastapi_app.openapi()
        paths = schema["paths"]
        self.assertIn("/api/chat/conversations", paths)
        self.assertIn("/api/chat/conversations/{conversation_id}/messages", paths)
        self.assertIn("/api/chat/conversations/{conversation_id}/regenerate", paths)
        self.assertIn("/api/chat/diagnostics", paths)
        self.assertIn("/api/chat/diagnostics/check", paths)
        self.assertIn("/api/chat/voice/status", paths)
        self.assertIn("/api/chat/voice/transcribe", paths)
        self.assertIn("/api/chat/voice/speak", paths)
        self.assertIn("/api/forensics/cases/{case_id}/evidence", paths)
        self.assertIn("/api/analysis/upload", paths)
        send = paths["/api/chat/conversations/{conversation_id}/messages"]["post"]
        request_schema = send["requestBody"]["content"]["application/json"]["schema"]["$ref"].split("/")[-1]
        self.assertIn("evidence_ids", schema["components"]["schemas"][request_schema]["properties"])
        self.assertIn("client_message_id", schema["components"]["schemas"][request_schema]["properties"])
        self.assertIn("external_provider_consent", schema["components"]["schemas"][request_schema]["properties"])
        self.assertIn("text/event-stream", send["responses"]["200"]["content"])


if __name__ == "__main__":
    unittest.main()
