# Production Deployment Readiness

## Supported deployment today

DeepGuard is supported as a local academic/demo application. The repository includes a single-instance Docker Compose configuration and Windows/Linux local launchers. The Compose file binds published API and frontend ports to loopback, runs the API container as a non-root user, persists SQLite/evidence/storage volumes, and sets container-level CPU and memory ceilings. The Compose image has not been built and exercised on a clean deployment host in this work session; its presence is not evidence of a verified production release.

## Local Compose demo

1. Install Docker Desktop or Docker Engine with Compose v2.
2. Copy `.env.example` to `.env` and replace `DEEPGUARD_SECRET_KEY` with a private random value of at least 32 characters. Keep `.env` outside source control and restrict access.
3. Start from the project root:

   ```powershell
   docker compose config
   docker compose up --build
   ```

4. Open `http://127.0.0.1:5500/`. Check `http://127.0.0.1:8000/health` and `/health/detailed`; the latter checks local dependencies/storage, not model accuracy.
5. Stop with `docker compose down`. Do not use `docker compose down -v` unless intentionally deleting all named volumes.

The Docker image currently installs from version ranges in `requirements.txt`. It is not pinned to a clean Linux lockfile, so rebuilds may resolve different dependency versions. The Windows `requirements.lock` is not a verified Linux container lock.

## Local Windows run

Follow [Installation](INSTALLATION.md), then use `run_windows.bat`. The SQLite database and evidence vault are local private data; do not expose their folders through a static file server. If ports 8000 or 5500 are already in use, stop only the DeepGuard process that owns the port or configure a separate local port and matching frontend/API origins.

## Required before network exposure

- Deploy behind HTTPS with a reviewed reverse proxy, HSTS/security headers, request timeouts, and body limits that do not exceed application limits.
- Use a supported server database and verify the Alembic migration chain on a disposable clone before upgrades. SQLite is for single-instance local use.
- Move untrusted parsers and inference into isolated durable workers with per-job CPU, memory, wall-clock, archive-depth, and decompression limits. Current API/automation tasks are in-process; container-wide limits are not per-job isolation.
- Replace process-local rate limits and concurrency counters with shared state before multiple API workers/replicas.
- Configure managed secrets, rotation, encrypted backups, tested restore, retention/deletion policy, monitoring, and incident response.
- Add MFA and secure account recovery. They are not implemented.
- Review all dataset/model rights and secure the project license before redistributing media, model weights, or the application.
- Complete source-disjoint independent model evaluations. Recorded prototype metrics are not a production acceptance basis.
- Perform dependency scanning, container scanning, threat modeling, penetration testing, parser fuzzing, load testing, and security review.

## Configuration

See `.env.example` and [Deployment](DEPLOYMENT.md). `DEEPGUARD_SECRET_KEY` is the JWT signing secret. `DEEPGUARD_DATABASE_URL` selects the SQLAlchemy database URL, but switching database engines does not itself create a supported production database/backup configuration. `DEEPGUARD_CORS_ORIGINS` must contain only exact trusted UI origins. Optional export signing keys must be stored outside the repository with restricted ACLs; public verification keys must be distributed through a separate trusted channel.

## Verification status

Backend unit/API/migration tests pass as recorded in [Final Project Status](FINAL_PROJECT_STATUS.md). The browser suite could not run because Playwright's Chromium executable is absent in this environment. A clean Docker build, deployment-image test, large/malformed upload test in a production image, and supported-browser/live microphone review are pending.
