# DeepGuard AI conversational upgrade and verification record

## Current architecture

- Existing FastAPI + SQLAlchemy backend and static HTML/CSS/JavaScript frontend; no framework replacement or bundler is required.
- Authenticated chat router exposes owner-scoped conversation CRUD, message history, streaming/regeneration, provider diagnostics and local voice routes. The current route/schema list is in [API Documentation](API_DOCUMENTATION.md) and generated at `/openapi.json` and `/docs`.
- Alembic revisions `0004`–`0007` add conversations, consent/idempotency, stable reply links and user-approved memories while preserving existing rows.
- The app uses native loopback Ollama for local text generation. A legacy hosted adapter is only used if an administrator deliberately changes configuration; each hosted message requires explicit consent.
- Read-only assistant tools can look up only authorized project/case/evidence records. Raw evidence is not sent to the model, and the assistant does not execute arbitrary commands, SQL or filesystem actions.
- Browser voice capture is explicit. Local whisper.cpp transcribes short WAV audio, the analyst reviews/edits the transcript before sending, and Windows `System.Speech` provides local playback. This is turn-based voice interaction, not real-time speech-to-speech.

## Delivered work

- Persistent owner-scoped conversations and memories; authenticated CRUD, streaming, regeneration, retries and safe Markdown rendering.
- Native Ollama request/stream handling, bounded provider settings, honest provider diagnostics and structured errors. Unavailable inference never produces a canned response.
- Explicit hosted-provider consent and audit flags; safe read-only evidence/project lookup; no raw evidence in model context.
- Authenticated `/api/chat/diagnostics`, `/api/chat/diagnostics/check`, `/api/chat/voice/status`, `/api/chat/voice/transcribe` and `/api/chat/voice/speak` routes. Provider diagnostics distinguish connectivity, model availability and optional inference success. Voice status reports local component readiness and no-cloud/no-retention flags.
- Local transcript review, local TTS, stop/pause and opt-in continuous voice in the existing frontend. Missing routes display restart guidance and do not cause a diagnostics retry loop.
- Pinned SHA-256-verified Windows installer, local preflight script and [submission runbook](SUBMISSION_RUNBOOK.md).

## Earlier verification on 2026-12-01

- Backend suite: **84 passed**, including migration coverage through `0007_assistant_memories`, authenticated diagnostics/voice requests, provider failure cases and OpenAPI routes.
- Playwright suite: **10 passed**, including missing-route guidance without repeated retries, transcript review before chat submission, streamed chat, consent and existing case/report workflows. The browser suite mocks API and microphone behavior.
- `scripts/check_local_assistant.py`: passed with Ollama 0.40.19, local `llama3.2:3b` generation, local Whisper assets and Windows speech readiness.
- Local Windows TTS→Whisper round trip passed and transcribed the synthetic sentence “Please review this suspicious message before trusting it.” A real browser microphone recording still needs to be shown live on the presentation machine.
- Existing report output was visually reviewed; no report-generation changes were needed.

## Earlier verification on 2026-12-09 (superseded by the current project status)

- Backend regression suite: **95 passed**. New coverage includes evaluator metrics, optional offline C2PA output/size handling, live-video WebSocket auth and response labeling, and case-package integrity.
- Playwright suite: **10 passed**, including case package download with originals excluded by default and explicit inclusion opt-in.
- JavaScript syntax checks passed for the main app, chat module and updated case-report E2E spec.
- The C2PA executable was not installed for a real signed/unsigned-media integration test; validator behavior is covered with mocked process output. Live call audio/video performance has not been evaluated on representative calls.

For the current 2026-12-12 test results, see [Final Project Status](FINAL_PROJECT_STATUS.md). The current backend suite has 115 passing tests. The current Playwright browser scenarios are blocked before execution by a missing Chromium binary, and the assistant grounding evaluator has no examiner-reviewed examples.

## Constraints and submission notes

- Keep credentials on the backend. The sample setup uses loopback Ollama and requires no paid provider key.
- Conversations belong to their authenticated creator. Linked-case access checks use the existing case authorization system.
- Model output is untrusted and cannot override saved analysis, evidence hashes, uncertainty or report conclusions.
- Scientific dataset validation, independent model evaluation/calibration and production deployment controls remain outside this assistant integration. The project is an academic decision-support prototype, not forensic proof.
