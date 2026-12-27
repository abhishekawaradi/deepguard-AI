# Security and Privacy Notes

## Implemented controls

- Passwords are hashed with Argon2 through `argon2-cffi`; hashes are not returned from auth endpoints.
- JWT access tokens expire after 60 minutes and include a per-token `jti`. `POST /auth/logout` records that ID in `revoked_tokens`; authenticated requests reject a revoked token. Upgraded tokens without a `jti` require re-login.
- The user account must be active. Cases, original evidence, analysis artifacts and reports use explicit owner, case-member, and administrator checks; unauthorized objects return not found. A case owner can grant an existing examiner `reviewer` (read-only) or `analyst` (contribute) access. Self-registration can only create analyst accounts.
- Uploaded filenames are sanitized before storage. New originals and working copies are stored in the private vault, outside the analysis-artifact route.
- `/storage/{path}` is not a static public mount. It accepts only constrained analysis-artifact paths and verifies the user's case ownership; successful access is recorded.
- Original evidence and report JSON/PDF exports are SHA-256 checked before transfer. HTML is built from the same checked report JSON, escapes untrusted values and contains no script.
- CORS defaults to the two local frontend origins and can be configured with `DEEPGUARD_CORS_ORIGINS`. CORS is not authentication.
- Registration requires a 12–128 character password and username limits; login and registration are rate-limited per client address. File and image upload bodies have server-side byte ceilings, streaming file persistence, and per-modality in-flight caps.
- Expensive image/video/audio/APK handlers are synchronous FastAPI routes and therefore run in Starlette's worker thread pool rather than blocking the event loop. The optional Docker deployment applies process memory and CPU limits.
- The signing secret is read from `DEEPGUARD_SECRET_KEY` (minimum 32 characters) or generated in the ignored local `database/.jwt_secret` file. Production deployments must set a managed secret.
- Conversations are owned by their creator. A linked case and each evidence reference are checked against the existing case-access policy on every operation and lookup.
- Chat providers receive the user's prompt and bounded, authorized stored analysis findings when a lookup is needed. Original uploads go through DeepGuard's existing analyzer and are not sent to the language-model provider. Provider keys are read only by the backend process.
- Provider tool calls are restricted to validated, read-only case/evidence lookups. The assistant cannot run code, shell commands, SQL or filesystem operations. Timeouts, output/context bounds, request limits and a concurrent-generation cap are configured server-side.
- URL analysis records the submitted string and does not issue a network request, which avoids SSRF in that route. No remote URL reputation fetch is performed.
- Unexpected modality/inference and report-persistence failures are logged server-side and return generic client messages; request validation errors may return a specific safe explanation. Protect server logs because exception traces can contain local diagnostic details.

## Controls still required before deployment

- Rate limits and in-flight caps are in-process demo controls. Multi-process deployment needs a shared limiter and durable queue; the current endpoints remain synchronous and do not expose durable job IDs or progress updates.
- The Docker container has coarse process CPU/memory limits, but there is no per-upload subprocess isolation, per-job timeout, archive-depth policy, or decompression-bomb budget. Do not process untrusted uploads on a public service until those worker controls are added.
- Administrator role changes are performed by a trusted local operator using `scripts/set_user_role.py`; there is no public admin user-management API. Team membership uses the case owner/admin gate and read-only vs analyst contribution permissions.
- Production HTTPS, reverse-proxy limits, secure headers, managed secrets, off-host backup key storage, retention/deletion policy and security monitoring remain deployment responsibilities. The local SQLite backup utility encrypts archives, but is not managed production backup infrastructure.
- Logout revokes the current token. Password reset, global logout, key rotation workflows and MFA are not implemented.
- Hash-linked custody records are tamper-evident within the returned database snapshot. For stronger assurance, sign and independently preserve periodic chain checkpoints; otherwise final-event deletion or coordinated database replacement is not detectable.
- Centralize exception logging, correlation IDs and retention before exposing this prototype to untrusted networks. Never put access tokens, original sensitive media or password hashes in logs or reports.

## Threat boundaries

This is an academic local prototype, not a hardened public multi-tenant service. Prompts and authorized stored findings leave the DeepGuard server when a provider is configured; select a provider and retention policy suitable for the case data. Do not upload evidence without authorization. Do not expose the SQLite DB or evidence vault as static files. Do not run untrusted uploads with elevated host privileges. Keep test fixtures synthetic or properly consented.
