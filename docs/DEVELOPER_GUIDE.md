# Developer Guide

## Repository map

- `backend/app/main.py`: FastAPI app, router composition, protected artifact route and health endpoints.
- `backend/app/api/`: auth, cases, reports, evidence/custody and modality adapters.
- `backend/app/services/evidence_service.py`: original/working-copy intake, hashes, custody chain, normalized results.
- `backend/app/services/report_service.py`: snapshot assembly, JSON/PDF generation and HTML rendering.
- `backend/app/database/`: SQLAlchemy entities, configurable engine, Alembic environment and schema revisions.
- `backend/app/api/chat.py`, `backend/app/services/chat_*.py`: owner-scoped conversation API, provider interface, context builder and authorized read-only evidence tools.
- `backend/app/security.py`, `dependencies.py`: password/JWT functions and current-user verification.
- `ai_engine/`: image, video, audio, URL, APK, text, provenance and fusion modules.
- `frontend/index.html`, `frontend/style.css`, `frontend/app.js`, `frontend/modules/`: static browser application and API client; no compile step. Playwright tests live in `frontend/e2e/`.
- `docs/`: project, security, evaluation and demonstration documentation.

## Change principles

1. Preserve the source modality report; normalize without rewriting the model's claim.
2. Do not convert raw scores into calibrated probabilities or use them as independent forensic truth.
3. Keep originals unchanged; operate on working copies; add a custody event for important access/analysis/export actions.
4. Check user ownership before returning case data, evidence, reports or visual artifacts.
5. Validate/report uncertainty, unsupported dependencies, missing quality estimates and limitations explicitly.
6. Add unit/API tests for changed behavior and keep fixtures small and synthetic. Do not claim ML validity from route tests.

## Add a modality adapter

1. Place modality-specific inference/measurement logic in `ai_engine/<modality>/` behind independently callable functions.
2. Add an authenticated FastAPI route that validates the requested case against the current user.
3. Use `acquire_file_evidence()` or `acquire_reference_evidence()` before analysis; do not process the only original.
4. On success, create the source `Analysis`, then call `complete_evidence_analysis()` with the source report. On failure, call `mark_evidence_analysis_failed()` and return a concise client message.
5. Extend `normalize_analysis()` only with observed source values; absent model/version/quality values stay explicit.
6. Add integration tests with the expensive model function stubbed and separate real model evaluation with an independently documented dataset.
7. Update API, model, dataset and completion documentation.

## Local quality checks

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -p "test_*.py"
node --check frontend\app.js
```

Compilation/import checks are not accuracy evaluation. For any changed modality, run a separately described, reproducible evaluation and report false positives, false negatives, dataset and limitations. See [Testing](TESTING.md) and [Model documentation](MODEL_DOCUMENTATION.md).

## Schema changes

Create a reviewed Alembic revision for every schema change. Test both a fresh database and an upgrade from the previous revision, and document backup/restore before modifying persisted columns. The baseline revision only creates missing tables and preserves pre-existing rows.
