# DeepGuard AI — System Architecture

## Scope

DeepGuard AI is a local, case-based forensic decision-support prototype. FastAPI exposes analysis and investigation APIs; SQLAlchemy stores users, cases, analyses, evidence metadata, custody events, report snapshots, owner-scoped conversations, and user-approved personal memories; a static HTML/CSS/JavaScript client provides the examiner workspace. Analysis code is organized under `ai_engine/` by modality. Original evidence and reports are stored in a private evidence vault; generated visual artifacts are stored separately and served only through an authenticated route.

## Request and evidence flow

```text
Examiner browser
  └─ static frontend/app.js
      └─ Bearer-authenticated FastAPI routes
          ├─ authentication and owner/team/admin case permission checks
          ├─ chat API → Ollama native /api/chat on loopback (default)
          │             ├─ authorized case evidence tools
          │             ├─ allowlisted read-only project source tools
          │             └─ user-scoped personal memory retrieval
          ├─ voice API → whisper.cpp CLI → local transcript
          │             └─ Windows System.Speech → WAV playback
          ├─ evidence intake service (safe name, original + working copy, SHA-256)
          ├─ modality engine (image / video / audio / URL / APK / text / provenance)
          ├─ normalized result + Analysis row
          ├─ custody event with previous-event hash
          └─ SQLAlchemy / SQLite + private evidence vault
                └─ case report snapshot → JSON, searchable PDF, HTML view
```

For uploaded files, the original bytes are saved in `database/evidence_vault/originals/`; the analysis engine reads a separately stored working copy. The intake service hashes both. URL analysis stores and hashes the submitted URL text and deliberately does not fetch the target. Analysis results and evidence metadata are linked to a case when a case ID is supplied. Owners and trusted administrators manage cases and memberships; analysts can contribute to assigned cases; reviewers have read-only case access.

Chat streams assistant text over authenticated SSE. Local Ollama uses its native HTTP API on a loopback endpoint, without a paid service or API key. Case-linked conversations never receive personal memories. General conversations retrieve only relevant user-approved notes. The read-only tool registry can inspect authorized evidence summaries and a bounded set of allowlisted source/documentation files; it cannot write files or execute shell, Python, or SQL. A file attached in chat goes through an existing DeepGuard modality endpoint; only its authorized evidence reference and stored analysis become model context.

Voice begins only after an explicit microphone action. The browser records mono PCM WAV, the authenticated backend validates and passes it to a configured local whisper.cpp binary, then deletes temporary audio. The transcript is inserted into the composer for user review before sending. Optional continuous mode restarts capture only after the user enables it and local speech playback completes. Windows `System.Speech` produces reply audio; there is no cloud transcription or TTS fallback. `scripts/setup_voice_windows.ps1` downloads pinned upstream runtime/model assets after the operator explicitly runs it; the application itself never downloads voice files.

## Modality adapters

| Modality | API route | Current implementation boundary |
|---|---|---|
| Image | `POST /api/analysis/upload` | Image forensic measurements, model classification and visual artifacts from existing image modules. Prototype model. |
| Video | `POST /api/video/upload` | Frame extraction and frame/temporal analysis using existing video and image modules. Coverage depends on decoding and sampling. |
| Audio | `POST /api/audio/upload` | Signal features, visualizations and a prototype classifier. |
| URL | `POST /api/url/analyze` | Local syntax and lexical indicators; no target fetch or external reputation lookup in this endpoint. |
| APK | `POST /api/apk/upload` | Static APK parsing and indicators when parser support is installed. No execution or sandbox detonation. |
| Text / screenshot | `POST /api/text/analyze` | Text indicators and image OCR through installed OCR support. OCR confidence and language handling are not validated uniformly. |
| Provenance | `POST /api/provenance/analyze` | File hash and metadata indicators plus optional offline C2PA Content Credentials inspection when `c2patool` is installed; missing credentials do not prove manipulation or authenticity. |

Each adapter keeps its source report. `normalize_analysis()` adds a common record containing acquisition identity, timestamp, method availability, model output, grouped findings, evidence quality, uncertainty, limitations, recommendations, integrity, validation context and reproducibility metadata. A raw model score is not promoted to a calibrated probability. Missing or unverified values remain explicit.

## Fusion and assessment

Fusion correlates matching categorical observations and preserves modality results. It does not average unrelated modality scores; a combined suspicion score is absent (`null`) unless a defensible validated statistical model is introduced. Automated per-evidence assessment stays `INCONCLUSIVE`. A case report uses an analyst-supplied assessment only when an interpretation is entered and uses controlled vocabulary.

## Persistence and reporting

Alembic applies the checked-in schema baseline at startup and preserves existing rows. Evidence rows reference cases and analysis rows. Custody records form hash-linked per-case/per-evidence sequences. Chat conversations reference their creator and optional case; messages cascade only when the conversation is deleted. Report generation creates a JSON snapshot and PDF from one Python report object; the HTML download renders from the hash-verified JSON snapshot. Every report and original-evidence download is case-authorized and hash-checked. HTML output escapes report values and has no script content. The PDF endpoint supports a concise review view and a complete archival view from the same snapshot.

## Runtime boundaries

The supplied UI is a static HTML/CSS/JavaScript app with a small API-client module and Playwright browser tests; no frontend compile step is required. Local runs use SQLite and a filesystem evidence vault. Expensive synchronous routes run in the framework thread pool, with per-modality in-process concurrency caps. There is no durable analysis job queue, progress API, per-job process sandbox, distributed rate limiter, or production observability. Docker Compose provides a single local container with coarse CPU/memory limits.

## Trust and scientific limits

Integrity checks establish whether current stored bytes match recorded digests; they do not prove who originally created an artifact. A hash-linked chain detects edits and ordering problems in the returned database snapshot, but does not independently detect deletion of the final event without an external checkpoint. Model explanations and heuristic indicators are decision aids. Neither model scores nor metadata alone establish forensic truth. See [Model documentation](MODEL_DOCUMENTATION.md), [Forensic methodology](FORENSIC_METHODOLOGY.md), [Security](SECURITY.md) and [Completion matrix](COMPLETION_MATRIX.md).
