# API Documentation

The authoritative interactive schema is served by FastAPI at `/docs` and `/openapi.json` when the API is running. Authenticated routes use `Authorization: Bearer <access_token>`. Register and login are public; all case, analysis, evidence, fusion and report routes require authentication unless noted. The backend returns 404s for resources that are not accessible to the caller.

## Health and root

| Method and path | Auth | Purpose |
|---|---|---|
| `GET /` | No | Service identity and online status |
| `GET /health` | No | Basic liveness response |
| `GET /health/detailed` | No | Database/storage readiness, dependency, external tool and model-file presence, Python/platform/CPU and optional memory details; no paths or secrets |

Detailed health reports installed files/dependencies, not actual model accuracy or successful inference.

## Authentication

| Method and path | Body | Purpose |
|---|---|---|
| `POST /auth/register` | JSON `{username,email,password}` | Creates an analyst account and returns a bearer token |
| `POST /auth/login` | JSON `{username,password}` | Verifies password and issues a 60-minute JWT |
| `POST /auth/logout` | Bearer token | Revokes this token ID server-side |

Passwords must contain 12–128 characters; usernames must contain 3–100 characters. Registration always creates role `analyst`. A trusted operator can provision a global administrator with `python scripts/set_user_role.py USERNAME admin --confirm`; no public registration request can grant a role.

## Cases

| Method and path | Purpose |
|---|---|
| `GET /api/cases` | List cases owned by the caller or shared with the caller; administrators can list all cases |
| `GET /api/cases?include_archived=true` | Include archived cases in the caller's accessible case list; archived cases remain read-only until restored |
| `POST /api/cases` | Create case; JSON fields `title` (3–255 chars), optional `description` (max 5000), optional `priority` (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`) |
| `GET /api/cases/{case_id}` | Case details and analysis history |
| `PATCH /api/cases/{case_id}` | Update title, description, status or priority; owner/admin only |
| `DELETE /api/cases/{case_id}` | Archive the case from the active register; owner/admin only; preserves evidence, reports and custody history |
| `POST /api/cases/{case_id}/restore` | Restore an archived case to the active register; owner/admin only |
| `GET /api/cases/{case_id}/members` | Owner/admin only: list examiner access |
| `PUT /api/cases/{case_id}/members` | Owner/admin only: add/update an existing account using `{email, permission}`; permission is `reviewer` or `analyst` |
| `DELETE /api/cases/{case_id}/members/{user_id}` | Owner/admin only: remove case access |

Owners and administrators can change case metadata and membership. Case analysts can review the case and contribute evidence/analyses. Reviewers can inspect case data and export reports but cannot add evidence, attach analyses, run fusion, or generate a new report snapshot. Admins are trusted database operators; there is no public user administration endpoint.

## Modality analysis

| Method and path | Request | Notes |
|---|---|---|
| `POST /api/analysis/upload` | Multipart `file` image, optional `case_id` | JPEG/PNG/WebP image analysis |
| `POST /api/video/upload` | Multipart `file`, optional `case_id` | Video upload, frame and temporal analysis |
| `POST /api/audio/upload` | Multipart `file`, optional `case_id` | Audio analysis; server code enforces a 100 MB limit |
| `POST /api/url/analyze` | JSON `{url,case_id?}` | URL syntax/lexical analysis; no target fetch |
| `POST /api/apk/upload` | Multipart `file`, optional `case_id` | Static APK analysis; server code enforces a 300 MB limit |
| `POST /api/text/analyze` | Multipart image `file`, optional `case_id` | OCR/screenshot text analysis; server code enforces 50 MB |
| `POST /api/provenance/analyze` | Multipart image `file`, optional `case_id` | Provenance/metadata analysis plus optional local C2PA inspection when `c2patool` is installed; server code enforces 50 MB |

### Live call audio screening (prototype)

| Method and path | Authentication | Request / behavior |
|---|---|---|
| `WS /api/audio/live/ws` | Send the current bearer token in the first JSON frame: `{"type":"auth","token":"..."}`; the allowed browser `Origin` is also checked | After a `ready` event, send binary mono 16 kHz PCM16 audio chunks of at most two seconds. The server analyzes rolling four-second windows every two seconds and returns `result` JSON with `signal`, raw `fake_probability`, `duration_seconds`, and `calibrated:false`. Send `{"type":"stop"}` or close the socket to end monitoring. |
| `WS /api/video/live/ws` | Same first-frame bearer authentication and browser `Origin` check | After a `ready` event, send sampled JPEG frames as binary messages, no larger than 512 KB each. The endpoint accepts at most 35 frames per minute, one monitor per account, and stops at 30 minutes. Results are uncalibrated visual screening signals, never caller identity or authenticity verification. |

This is experimental screening for a browser call tab/window whose audio the user explicitly shares. Optional video screening samples a face crop every three seconds only after a separate opt-in; each frame is processed in memory and discarded. The browser sends enabled modalities to the configured DeepGuard API; the default local setup runs the API on the same computer. Audio windows and video frames are not stored; each modality has one monitor per signed-in account and a 30-minute session cap. A high raw prototype score is a warning cue, not proof of AI generation. The current audio model's small test and the image model's weak independent evaluation do not establish live-call performance; low scores do not prove the caller is genuine. The feature cannot attach to ordinary phone calls or other applications unless their media is made available through the browser's user-controlled share dialog.

Server request-body and file ceilings are enforced before expensive work: image 20 MB, video 200 MB, audio 100 MB, APK 300 MB, OCR/text 50 MB, and provenance 50 MB (multipart overhead is separate). Most completed modality responses include the source report plus a `forensic_result` normalized record. Raw modality fields may differ; use the normalized result for shared semantics and the source report for modality-specific detail. In-process request throttles and modality concurrency limits can return HTTP 429 or 503 with `Retry-After`; a shared production limiter/job queue is not yet provided.

## Forensic evidence and custody

| Method and path | Purpose |
|---|---|
| `GET /api/forensics/cases/{case_id}/evidence` | List case evidence identities and acquisition metadata |
| `GET /api/forensics/cases/{case_id}/chain` | Return case custody events and snapshot verification |
| `GET /api/forensics/cases/{case_id}/chain/verify` | Recompute event hashes and sequence checks |
| `GET /api/forensics/cases/{case_id}/reviews` | Read append-only examiner finding reviews and latest-per-reviewer disagreements for an accessible case |
| `POST /api/forensics/evidence/{evidence_id}/reviews` | Owner/analyst only: append `{finding_id, decision, rationale, corrected_text?}` where decision is `ACCEPTED`, `REJECTED`, or `CORRECTED`; corrections require text, rationale must be at least 8 characters, and original AI finding is preserved |
| `GET /api/forensics/cases/{case_id}/export.zip?include_originals=false` | Download a case snapshot with SHA-256-indexed evidence metadata, analyses, report JSON/PDF files, custody-chain snapshot, and finding-review history. Original files are excluded by default; `include_originals=true` opts in and verifies each original hash. URL reference values are never included. Optional Ed25519 manifest signing requires a private key path outside the repository; verification needs a separately trusted public key. |
| `GET /api/forensics/evidence/{evidence_id}/download` | Case-authorized original download after SHA-256 check |
| `GET /api/forensics/evidence/{evidence_id}/analysis-report` | Case-authorized saved source analysis report |
| `GET /storage/{artifact_path}` | Protected generated image/visual artifact; case ownership required |

## Reports and fusion

| Method and path | Purpose |
|---|---|
| `POST /api/reports/attach` | Attach an analyst-supplied analysis JSON record to a writable case (legacy/manual path) |
| `GET /api/reports/case/{case_id}` | List saved analyses for an accessible case |
| `DELETE /api/reports/case/{case_id}` | Clear live analysis rows and linked structured results; owner/admin only. Original evidence, report snapshots, artifacts and custody/audit history remain preserved |
| `POST /api/reports/case/{case_id}/forensic` | Generate immutable report snapshot; JSON fields `assessment` and `interpretation` |
| `GET /api/reports/{report_id}/forensic.json` | Hash-checked JSON export |
| `GET /api/reports/{report_id}/forensic.pdf` | Hash-checked full PDF export; `?view=summary` renders a concise review PDF from the same hash-verified JSON snapshot, retaining identities, hashes, findings and assessment while summarizing long event tables |
| `GET /api/reports/{report_id}/forensic.html` | HTML rendered from the hash-checked JSON snapshot; response hash in `X-Content-SHA256` |
| `POST /api/fusion/analyze` | Session fusion; body may include `image`, `video`, `audio`, `url`, `apk`, `text`, `provenance` objects |
| `POST /api/fusion/case/{case_id}` | Correlate saved evidence/analyses for a writable case |

## Conversational forensic assistant

Every chat route requires the authenticated bearer token. A conversation belongs to its creator; linking a case does not transfer ownership. Case and evidence lookups use the existing case-access policy and return 404 when a record is not accessible.

| Method and path | Request / response | Purpose |
|---|---|---|
| `POST /api/chat/conversations` | JSON `{title?, case_id?}`; returns conversation identity and timestamps | Create an owner-scoped conversation, optionally linked to an accessible case |
| `GET /api/chat/conversations?q=&limit=` | Returns `{conversations, count}` | List and title-search the current user's history |
| `GET /api/chat/conversations/{conversation_id}` | Returns conversation metadata plus ordered `messages` | Load a conversation and stored messages |
| `GET /api/chat/conversations/{conversation_id}/messages` | Returns ordered message records | Refresh message history |
| `PATCH /api/chat/conversations/{conversation_id}` | JSON `{title}` | Rename an owned conversation |
| `DELETE /api/chat/conversations/{conversation_id}` | `204 No Content` | Delete an owned conversation and its chat messages; evidence and case records remain intact |
| `GET /api/chat/diagnostics` | Safe provider/configuration state; never returns credentials or contacts a provider | Explain a missing key, model, SDK, or endpoint |
| `POST /api/chat/diagnostics/check` | JSON `{test_generation?: boolean}` | Explicitly check provider connectivity; when requested, send a minimal standalone `OK` prompt without case or conversation data |
| `POST /api/chat/conversations/{conversation_id}/messages` | JSON `{content, evidence_ids?, edit_message_id?, client_message_id?, external_provider_consent?}`; `text/event-stream` | Store a message and stream an assistant response. A client ID makes retries idempotent; reusing it for different text/evidence returns `409`. An edit replaces a prior user message and removes later chat turns before regenerating. |
| `POST /api/chat/conversations/{conversation_id}/regenerate` | JSON `{external_provider_consent?}`; `text/event-stream` | Regenerate the response to the latest user message |
| `GET /api/chat/memories` | Returns up to 200 memories owned by the caller | List approved personal preferences, projects, tasks, and decisions |
| `POST /api/chat/memories` | JSON `{category, content}` | Explicitly save a personal memory; credential-like strings are rejected |
| `PATCH /api/chat/memories/{memory_id}` | JSON `{category?, content?}` | Correct an owned memory |
| `DELETE /api/chat/memories/{memory_id}` | `204 No Content` | Forget an owned memory |
| `GET /api/chat/voice/status` | Local component readiness | Check whisper.cpp and local Windows speech availability without contacting a cloud service |
| `POST /api/chat/voice/transcribe` | Multipart `file` containing mono 16 kHz 16-bit PCM WAV; max 8 MB / 60 seconds | Transcribe locally; input audio is temporary and not retained |
| `POST /api/chat/voice/speak` | JSON `{text}` (1–4,000 characters); returns `audio/wav` | Generate speech with Windows `System.Speech` on the local backend |

The SSE event names are `meta` (message IDs), `status`, `delta` (text chunks), `tool_status` (authorized read-only lookup), `done`, and `error`. Client disconnects cancel the provider stream and persist the assistant message as `interrupted`; provider failures are stored as `failed` without exposing stack traces or credentials. The context includes a bounded number of complete stored messages. Local Ollama requests use its native API on loopback, with a configurable timeout/output cap. Chat generations and provider diagnostic requests share the per-client request and concurrency limits.

Read-only tools expose the linked case evidence inventory, stored analysis results for authorized evidence, and small allowlisted project source/documentation files. Project tools exclude secrets, databases, evidence, model weights, dependency directories, and generated data. The model cannot write files, execute Python, shell commands, or SQL, and chat does not trigger a new analysis. To analyze an attachment, the browser sends it to the existing authenticated image, video, audio, APK, OCR/text, or provenance endpoint; only the resulting evidence ID and authorized stored analysis summary are passed to chat. Raw forensic files are not sent to the language-model provider.

The sample configuration is local-only and does not require an API key. Hosted provider support from the existing adapter is not configured by the sample and requires explicit per-message consent if an administrator overrides the local provider. The consent is recorded on the user message. Clicking **Test AI connection** sends only a short standalone prompt to the configured model, without case or conversation data.

The generated schema, including all request and response models, is available at `/openapi.json` and `/docs`.

The sample `.env.example` selects local Ollama with `DEEPGUARD_AI_PROVIDER=ollama`, `DEEPGUARD_AI_MODEL=llama3.2:3b`, and `DEEPGUARD_AI_BASE_URL=http://127.0.0.1:11434`. The app uses `/api/chat` and refuses non-loopback Ollama endpoints. It never falls back to a paid provider when the local runtime or model is missing. Voice paths are `DEEPGUARD_WHISPER_CPP_EXE` and `DEEPGUARD_WHISPER_MODEL_PATH`; the optional Windows setup script installs pinned upstream files after explicit operator invocation. Status checks verify both the whisper.cpp executable/model and whether a Windows speech voice is actually usable. Other limits are `DEEPGUARD_AI_TIMEOUT_SECONDS`, `DEEPGUARD_AI_MAX_OUTPUT_TOKENS`, `DEEPGUARD_CHAT_CONTEXT_MESSAGES`, `DEEPGUARD_CHAT_MAX_MESSAGE_CHARS`, and `DEEPGUARD_CHAT_REQUESTS_PER_MINUTE`. Personal memories are only retrieved for matching unlinked conversations; case-linked conversations do not receive them. Restart the API after changing configuration.

`GET /api/chat/diagnostics` returns safe, static configuration state without contacting a provider. `POST /api/chat/diagnostics/check` explicitly checks the configured provider and model, and optionally performs a standalone generation check. Its response distinguishes `connectivity_checked`, `connectivity` (`available`, `failed`, `not_configured`, or `not_checked`), nullable `model_available`, `test_generation_requested`, and `test_generation` (`not_requested`, `succeeded`, or `failed`), with a safe `error_code` and user-facing `message`. HTTP 200 means the diagnostic request was processed; inspect these fields to determine provider readiness. Missing credentials, unavailable services, missing models, timeouts and inference failures are reported as structured diagnostic results rather than as a missing route.

`GET /api/chat/voice/status` reports `transcription_ready`, `tts_ready`, `voice_ready`, engine names, and the fixed privacy flags `cloud_fallback: false` and `audio_retained: false`. It is an authenticated status read and does not run transcription or send a cloud request. See the generated `/openapi.json` for the full schemas and response fields.

## Calibration readiness

| Method and path | Purpose |
|---|---|
| `GET /api/calibration/status` | Authenticated, read-only status for image, video, audio, URL, APK, text/OCR, provenance and case-fusion calibration. Includes model identity, probability applicability, evaluation-data summaries and metrics when present. It does not expose artifact filesystem paths, per-sample hashes, or source IDs. |

The current image model supports offline temperature scaling. See [Model calibration workflow](CALIBRATION.md) for the audit, signed artifact requirements, three-manifest split rules, and commands. Fitting is not exposed as an API operation. A fitted but unevaluated artifact is `INSUFFICIENT_DATA`; calibrated probability output remains withheld until a compatible, integrity-verified artifact passes independent evaluation. Canonical modality statuses are `NOT_CONFIGURED`, `INVALID_ARTIFACT`, `MODEL_MISMATCH`, `INSUFFICIENT_DATA`, `EVALUATION_FAILED`, `CALIBRATED`, and `NOT_APPLICABLE`. Video, audio, and fusion are not reported as calibrated; rule-based modalities report calibration as not applicable.

The case report's overall assessment is `INCONCLUSIVE` unless an analyst supplies non-empty interpretation. The HTML, PDF and JSON are generated from a single report snapshot. All conclusion fields are bounded by report limitations.

Examiner review records are append-only through the API and include a snapshot hash, reviewer, time, rationale and custody event. They are included in report and case-package snapshots. This is an application-level audit record; it does not provide an external timestamp authority or independent database checkpoint.

Case removal is a reversible archive operation, not physical deletion. Archived cases remain readable and can be included with `include_archived=true`; write operations are blocked until restoration. Clearing analysis history removes live analysis rows and structured evidence results but leaves preserved originals and immutable report snapshots available. The clear operation is recorded in the case custody chain.

Unexpected server failures return generic client messages; detailed exception traces are written to server logs. Input validation failures use user-facing 4xx responses. Logs must be protected because diagnostic traces can include local details.

## Common result fields

New normalized evidence results include: `case_id`, `evidence_id`, `modality`, `timestamp`, `integrity`, `evidence_quality`, `method`, `tool`, `model_version`, `findings`, supporting/contradicting/non-diagnostic evidence groups, `model_output`, `engineering_score`, `uncertainty`, `limitations`, `recommendation`, `controlled_assessment`, `model_validation` and `reproducibility`. Unknown values remain `NOT_REPORTED`, `UNASSESSED`, `NOT_QUANTIFIED`, `NOT_VALIDATED` or `null`.
