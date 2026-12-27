# Testing and Validation Report

## Test command

From the project root on Windows:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -p "test_*.py"
cd frontend
npm ci
npx playwright install chromium
npm run test:e2e
```

The backend uses the Python standard-library `unittest` runner and FastAPI `TestClient`. Record the latest command output in the project hand-in; results below are updated only after an actual run in this workspace.

## Coverage present

- Password registration/login path and protected API behavior.
- Owner, administrator, analyst-member and read-only reviewer access for cases, evidence, reports and protected artifacts.
- Case-team access: analyst members can contribute, reviewers can read but cannot write, and owner/admin boundaries are checked.
- Logout token revocation and safe client errors for unexpected failures.
- Original/working-copy separation, filename sanitation, SHA-256 and tamper detection in custody snapshot.
- Normalized result identity, integrity, explicit calibration/uncertainty state.
- Image temperature-scaling fit/evaluation using explicitly synthetic fixtures; pending parameters remain unused until independent source/hash-disjoint evaluation, NLL/Brier regressions fail closed, and malformed/incompatible artifacts are rejected.
- Calibration manifest rights fields, safe relative paths, binary class mapping and leakage checks.
- Authenticated modality-specific calibration status and PDF display of calibrated values/metrics only for a compatible, independently evaluated artifact.
- Categorical fusion preserves source scores and does not produce an unsupported combined score.
- JSON/PDF/HTML report export and report reproducibility/escaping.
- Summary PDF uses the same hash-verified JSON report snapshot as the full export.
- Concise review PDF keeps evidence IDs and hashes, model/risk score semantics, findings, controlled assessment and uncertainty, while sampling long custody/audit tables; full details remain in the full PDF and JSON snapshot.
- Report rendering distinguishes uncalibrated model outputs from recorded heuristic risk scores and does not call heuristic scores model confidence.
- Case archive/restore access, read-only archived state and custody-chain verification.
- Clearing live analysis history preserves original evidence bytes and hash, previous report snapshots and a valid custody chain.
- Alembic baseline creates a fresh schema and upgrades a pre-archive legacy schema without dropping rows.
- Owner-scoped conversation CRUD, authorization, case/evidence lookup limits, provider error handling, SSE persistence and generated chat OpenAPI schemas.
- Owner-scoped personal memory create/list/correct/delete, secret-like content rejection, relevance filtering and case-linked memory separation.
- Native Ollama request/tool conversion, streamed text/tool calls, model-not-found/connectivity errors and local provider diagnostics using mocked HTTP transports.
- Local voice endpoint authorization, WAV format/size validation, mocked whisper.cpp execution, missing-runtime reporting and no-cloud/no-retention status.
- Read-only approved project source lookup, bounded search, and path traversal/secret/binary exclusion.
- Safe provider configuration/connectivity/generation diagnostics, credential redaction, explicit remote-provider consent, recorded consent, client-ID idempotency, changed-payload rejection and stable assistant reply links.
- Mocked native Ollama HTTP streams/tool calls and optional hosted-provider streams, including the test-generation diagnostic prompt; no test contacts a live provider.
- Playwright chat streaming, explicit consent before a remote-provider send, safe Markdown rendering and inert raw HTML output.
- Detailed health response shape.
- Selected modality upload/API flows using small fixtures.
- Heuristic result labeling and validation-state regressions.
- Known source-video ID overlap detection for the frame naming pattern used in the bundled image set.

## New coverage in the current implementation

- Expanded binary detector metrics, probability-input validation, confidence intervals, and reliability-bin calculations.
- Offline C2PA wrapper behavior, including an absent validator, bounded output, path-safe errors, and disabled remote manifest/OCSP fetches.
- Case ZIP package membership, report PDF/JSON inclusion, custody-chain snapshot, and per-entry SHA-256 integrity.
- Append-only examiner finding reviews, case-access restrictions, preserved original findings, report/ZIP inclusion, and review hash integrity.
- Encrypted SQLite backup creation, AES-GCM authentication/tamper rejection, hash-checked restore, and refusal to overwrite a non-empty destination.
- Live audio detector window validation and server-side processing-latency reporting. This unit test does not validate live call performance.
- LiveShield consent/session ownership, examiner review, event-chain integrity, WebSocket detector wiring and frame metadata persistence. Playwright also has a canceled-share/deep-link scenario; browser execution depends on the installed Chromium binary.

## Test limits

Some modality integration tests stub the ML/audio/video/APK/OCR engines. They prove route wiring, evidence persistence and response handling only. They do not demonstrate model accuracy, parser safety, workload limits or all edge-case behavior. Playwright mocks the API boundary and verifies browser workflows; it is not a live API deployment test. The full master-prompt edge-case matrix (huge media, variable FPS, malformed archives, noisy audio, OCR language coverage, conflicting independent expert findings) remains incomplete.

## Scientific evaluation artifacts

The numeric project artifacts are summarized in [Model Documentation](MODEL_DOCUMENTATION.md) and [Dataset Documentation](DATASET_DOCUMENTATION.md). The image classifier's recorded 30-item test set has 56.7% accuracy, 40.0% fake recall and 0.453 ROC-AUC. The audio classifier's saved 20-item test set has 85.0% accuracy. Both are prototype results, uncalibrated and not independently externally validated. No evaluation metrics are recorded for the other modality pipelines.

## Latest local engineering checks

Verified on 2026-12-12 with Python 3.13.7 and Node.js 22.18.0: `python -m unittest discover -s backend\tests -p "test_*.py"` completed **119 passed**. `node --check frontend\app.js`, `node --check frontend\modules\chat.js`, `node --check frontend\modules\liveshield.js`, `node --check browser_extension\popup.js`, PowerShell parser validation for the LiveShield cascade setup script, and Python `compileall` for the changed backend modules all passed. These are engineering checks using isolated SQLite fixtures and synthetic/mock evidence; they are not scientific model validation.

The Playwright command was retried with `PLAYWRIGHT_PORT=5501` for 12 scenarios, including the new LiveShield deep-link/canceled-share case. Chromium launch fails because the configured Playwright browser executable is not installed; a direct launch confirmed the missing executable path. The test bodies did not run. The runner's workers did not finish teardown, so that attempt was interrupted after recording the launch failure; no E2E pass is claimed. Docker is not installed. Keyboard, screen-reader, mobile, live microphone/call capture, deployment-image and production database checks remain unperformed.

The assistant grounding scorer ran against an empty examiner-review JSONL and returned `INSUFFICIENT_REVIEWED_DATA`; all grounding metrics are null. This is the honest current result, not a passing assistant quality benchmark.

The separate `scripts/check_local_assistant.py` preflight passed on this Windows host: Ollama 0.40.19 reported `llama3.2:3b` available, a synthetic generation succeeded, the pinned Whisper executable/model were found, and Windows System.Speech reported an installed voice. A temporary-database authenticated chat API smoke test also returned HTTP 200 with a completed SSE response from the live local model; a valid `{content: ...}` request did not reproduce the reported 422. A local Windows TTS→Whisper round trip transcribed the generated synthetic sentence, “Please review this suspicious message before trusting it.” The real browser microphone still requires a live manual presentation check. These checks contain no case or conversation content.

A report was rendered from an existing real case snapshot in the local database: 8 evidence items, 16 embedded image objects in the full PDF, valid custody snapshot, and matching evidence identities and SHA-256 values. The full PDF had 69 readable pages and no empty text pages. The concise review view rendered 10 pages from the same snapshot; representative cover, analysis, evidence, visualization, custody and audit pages were visually inspected. This iteration also rendered pages 1–3 from `output/pdf/DeepGuard_AI_DG-ABHISHEK-9_Forensic_Report.pdf`; headings, tables, hash fields and page footers are readable, with long hashes and evidence IDs wrapping within their cells. QA images were written under `tmp/pdf-review` and are not deliverables.

The dataset audit inspected 640 paths, found 200 exact duplicate image groups and 12 filename-derived image source IDs crossing the existing splits. Candidate image groups are source-disjoint under the recognized filename rule; the audio candidate still shares 17 attack IDs across splits. All local dataset rights and lineage remain unverified. No model was retrained and no calibration artifact was generated. The root `LICENSE` file remains empty and requires a rights-holder decision before redistribution.

A route-test pass is not a scientific-evaluation pass. If the environment changes, re-run both commands and update the date, Python version and results instead of copying this record.
