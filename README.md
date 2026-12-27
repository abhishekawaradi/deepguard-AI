# DeepGuard AI

**DeepGuard AI: A Multimodal Deepfake, Scam & Digital Forensics Detection System Using Explainable AI, Digital Forensics and Content Provenance** is a case-based multimodal evidence analysis system with FastAPI, SQLAlchemy, and a static browser frontend. Its conversational workspace explains existing authorized evidence records and can route uploaded files through the project's existing modality analyzers.

## Install and run locally on Windows

See [docs/INSTALLATION.md](docs/INSTALLATION.md) for a clean environment setup, optional tools and first-use workflow. `requirements.lock` pins the verified Windows/Python 3.13.7 environment; `requirements.txt` is the portable version-range declaration used for other platforms and the current container build.

From the project root, start the API and frontend together:

```powershell
.\run_windows.bat
```

Open [http://127.0.0.1:5500](http://127.0.0.1:5500). The API defaults to `http://127.0.0.1:8000`; set `window.DEEPGUARD_API_URL` before `app.js` in `frontend/index.html` if the API is hosted elsewhere. Set `DEEPGUARD_CORS_ORIGINS` to a comma-separated allowlist when frontend origins change. FastAPI API documentation is at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

Conversational generation defaults to a local Ollama model through its native loopback API. The sample configuration requires no paid API or key and never falls back to a hosted model. A legacy hosted text adapter remains available only when an administrator changes the provider configuration and the user explicitly consents per message. Optional voice uses local whisper.cpp transcription and Windows speech synthesis; run `scripts/setup_voice_windows.ps1` once to install the pinned local speech files. The chat workspace includes experimental live browser-call screening: shared audio is monitored and video-frame screening is a separate opt-in. The existing uncalibrated models do not establish caller authenticity or live-call performance. Follow [docs/SUBMISSION_RUNBOOK.md](docs/SUBMISSION_RUNBOOK.md) for the voice assistant demo and final checks. User-approved memories are editable and kept out of case-linked chats. See [docs/INSTALLATION.md](docs/INSTALLATION.md) for Windows setup and [docs/API_DOCUMENTATION.md](docs/API_DOCUMENTATION.md#conversational-forensic-assistant) for routes, memory isolation, and limits.

Before a LiveShield video demo, install the OpenCV face-cascade asset once: `powershell -ExecutionPolicy Bypass -File .\scripts\setup_liveshield_face_cascade.ps1`. This downloads the frontal-face XML from the [official OpenCV contrib source](https://github.com/opencv/opencv_contrib/blob/5.x/modules/xobjdetect/data/haarcascades/haarcascade_frontalface_default.xml). Restart the backend afterward. If internet access is unavailable, set `DEEPGUARD_FACE_CASCADE_PATH` to a valid local XML path before starting the backend.

Alembic applies the schema baseline at API startup and preserves existing rows. Set `DEEPGUARD_SECRET_KEY` to a private value of at least 32 characters for a managed deployment. If it is not set, a persistent local key is created at `database/.jwt_secret`; this file and the local database/evidence vault are ignored by Git.

Readiness endpoints are `/health` (liveness) and `/health/detailed` (database/storage and optional dependency/model-file presence). Detailed health does not establish model accuracy. Sign out revokes the current token server-side when the API is reachable.

## Evidence handling

New uploaded originals are SHA-256 hashed and stored under the private `database/evidence_vault/originals` tree. Analysis runs against a separately hashed working copy. Derived visual artifacts under `/storage` are served through an authenticated route and checked against case access; they are not exposed by a public static mount. Case owners can grant existing accounts reviewer (read-only) or analyst (contributor) access. Global admins are provisioned by a trusted local operator. Original downloads and report exports are checked against their recorded hashes.

Case chain events use SHA-256 hash links. Verification detects event edits, sequence gaps, and reordering in the supplied database snapshot. Detecting deletion of the final event requires an independently stored checkpoint. URL analysis records and hashes the submitted URL string; it does not fetch the target URL.

Forensic reports are versioned JSON snapshots, searchable PDF exports and HTML views rendered from the hash-verified JSON snapshot. Automated outputs are retained as observations, model outputs, uncertainty, and limitations. The report remains inconclusive unless an analyst provides an interpretation. Prototype scores are not presented as calibrated forensic confidence. Where available, report validation metrics are read from the project’s recorded image and audio evaluation artifacts; they are not claims of external validation.

## Project documentation

- [Completion matrix and honest project status](docs/COMPLETION_MATRIX.md)
- [System architecture](docs/SYSTEM_ARCHITECTURE.md) · [API](docs/API_DOCUMENTATION.md) · [Database](docs/DATABASE_DESIGN.md)
- [Security](docs/SECURITY.md) · [Forensic methodology](docs/FORENSIC_METHODOLOGY.md)
- [Models](docs/MODEL_DOCUMENTATION.md) · [Calibration workflow](docs/CALIBRATION.md) · [Datasets](docs/DATASET_DOCUMENTATION.md) · [Testing](docs/TESTING.md)
- [Examiner manual](docs/USER_MANUAL.md) · [Developer guide](docs/DEVELOPER_GUIDE.md) · [Deployment](docs/DEPLOYMENT.md)
- [Final-year report material](docs/PROJECT_REPORT.md) · [25-slide presentation script](docs/FINAL_YEAR_PRESENTATION.md) · [80 viva questions and answers](docs/VIVA_QA.md)
- [LiveShield architecture](docs/LIVESHIELD_ARCHITECTURE.md) · [integration](docs/LIVESHIELD_INTEGRATION.md) · [browser support](docs/LIVESHIELD_BROWSER_SUPPORT.md) · [API](docs/LIVESHIELD_API.md) · [model evaluation](docs/LIVESHIELD_MODEL_EVALUATION.md) · [security](docs/LIVESHIELD_SECURITY.md) · [testing](docs/LIVESHIELD_TESTING.md) · [limitations](docs/LIVESHIELD_LIMITATIONS.md)
- [Competition readiness plan](docs/COMPETITION_READINESS_PLAN.md)
- [Final project status](docs/FINAL_PROJECT_STATUS.md) · [Production deployment gates](docs/PRODUCTION_DEPLOYMENT.md) · [Security checklist](docs/SECURITY_CHECKLIST.md) · [Encrypted backup/restore](docs/DATABASE_BACKUP_AND_RESTORE.md)

## Checks

Run the backend suite:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -p "test_*.py"
```

Check the browser controller syntax:

```powershell
node --check frontend/app.js
node --check frontend/modules/chat.js
node --check frontend/modules/liveshield.js
node --check browser_extension/popup.js
```

Run the chat browser checks from `frontend/` with `npm run test:e2e` after installing Playwright and its Chromium browser as documented in [docs/INSTALLATION.md](docs/INSTALLATION.md#frontend-browser-checks).

The modality upload integration test uses small local fixtures and stubs the expensive ML components to exercise API routing, evidence persistence, and response handling. It does not validate model accuracy or replace modality-specific model evaluation.
