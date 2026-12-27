# Deployment Guide

## Supported modes

The repository supports a local academic demonstration using FastAPI, SQLite,
the filesystem evidence vault, and the static frontend. A Docker Compose setup is
also provided for a single local instance. It binds the API to `127.0.0.1:8000`
and the UI to `127.0.0.1:5500`, persists database/evidence/report data in named
volumes, runs the API as a non-root user, and applies container CPU/memory caps.
Neither mode is a hardened public production service.

## Docker Compose

From the project root in PowerShell:

```powershell
Copy-Item .env.example .env
# Replace DEEPGUARD_SECRET_KEY in .env with a private random value of 32+ characters.
docker compose up --build
```

Open `http://127.0.0.1:5500/`; the API is at `http://127.0.0.1:8000/` and
`/docs`. Docker applies Alembic upgrades at API startup. The named volumes
persist the database and evidence data across container recreation. Preserve and
back up all four named volumes together. Do not remove the volumes when stopping
the demonstration if the records must be retained.

## Local run

Install the Python environment described in [Installation](INSTALLATION.md)
and run `run_windows.bat` or `./run_linux.sh`. Windows/Python 3.13 can use the exact
local lock; other platforms should resolve `requirements.txt`. The helper starts both services
with explicit loopback binding, avoiding a second-start attempt when an API is
already bound to port 8000.

## Before exposing beyond localhost

1. Use a supported server database and a reviewed backup/restore procedure.
2. Set `DEEPGUARD_SECRET_KEY` from a managed secret store; rotate it with a token invalidation plan.
3. Restrict CORS to the deployed UI origin and terminate TLS at a trusted proxy.
4. Enforce reverse-proxy limits and timeouts consistent with backend upload ceilings.
5. Put evidence and reports on encrypted, access-controlled storage with audited backup, restore, retention, and deletion procedures.
6. Restrict network egress. URL analysis currently does not fetch submitted destinations.
7. Add isolated per-job worker processes with time, memory, CPU, archive-depth, and decompression limits. The current implementation uses FastAPI's thread pool and in-process concurrency caps, not a durable job queue.
8. Replace in-memory throttles with a shared limiter for multiple API processes.
9. Add password recovery, MFA/session policy, monitoring, patch cadence, key rotation, and incident response before handling sensitive evidence.
10. Run backend and browser tests plus modality-specific scientific evaluation in the exact deployment image. The container dependency set uses version ranges and must be locked and verified for the chosen Linux/Python target before production.

## Configuration

| Variable | Purpose | Default |
|---|---|---|
| `DEEPGUARD_SECRET_KEY` | JWT signing secret, at least 32 characters | Persistent local key under `database/.jwt_secret` |
| `DEEPGUARD_DATABASE_URL` | SQLAlchemy database connection | SQLite at `database/deepguard.db` |
| `DEEPGUARD_CORS_ORIGINS` | Comma-separated browser origins | Localhost and loopback on ports 5173 and 5500 |
| `DEEPGUARD_IMAGE_MODEL_PATH` | Optional image checkpoint override | Bundled prototype checkpoint |
| `DEEPGUARD_AUDIO_MODEL_PATH` | Optional audio checkpoint override | Bundled prototype checkpoint |
| `window.DEEPGUARD_API_URL` | Frontend API origin, set before `app.js` | `http://127.0.0.1:8000` |

Do not print secrets in deployment logs or commit `.env` files. Detailed health
reports readiness state, not model accuracy or scientific validation.

## Operational endpoints

- `GET /health`: API liveness.
- `GET /health/detailed`: database/storage readiness and optional dependency, tool, and checkpoint file presence.
- `/docs`: interactive API schema; disable or protect it if policy requires.

## Database and evidence backup

Stop writes before taking a consistent copy or use a SQLite-aware backup
method. Back up the database, signing key, and private evidence vault together;
preserve file permissions and encryption, and periodically verify restoration
plus report/evidence hashes. The custody chain is only as strong as the
integrity and availability of the database and independently retained
checkpoints.
