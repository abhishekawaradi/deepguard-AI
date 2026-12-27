# Security Checklist

This checklist describes controls observed in the repository and outstanding requirements. A checked code path does not mean an independent security audit has occurred.

## Implemented in the application

- Passwords use Argon2 hashing; session tokens expire and support server-side revocation on logout.
- Authenticated users, explicit case membership, case owner/admin checks, and reviewer read-only access protect case data and downloads.
- Uploads have file/body limits, sanitized storage names, streamed writes, private originals, working copies, and per-modality in-flight caps.
- Original evidence and report exports are hash-checked. Protected analysis artifacts require authenticated case access.
- Case custody events are hash-linked. Examiner finding decisions are appended as review records without changing original AI findings.
- Case export manifests can optionally be signed with Ed25519. The private key is supplied by a filesystem path outside source control; the verifier requires a separately trusted public key to verify identity.
- The new local backup utility encrypts archives with AES-256-GCM and verifies authenticated integrity before inspection/restoration. The key is supplied outside the repository.
- CORS uses an origin allowlist. URL analysis does not fetch the submitted destination, so that route does not perform remote SSRF-prone requests.
- Browser rendering uses text nodes for untrusted assistant content; HTML reports escape untrusted values.
- The optional local assistant has bounded, read-only evidence tools; media parsing and model execution are not exposed as assistant tools.
- Live shared-call monitoring requires an explicit browser share action, separate opt-in for sampled video, visible stop controls, bounded message sizes/rates, and in-memory processing. It is marked experimental and unvalidated.

## Outstanding before production or sensitive case use

- Isolated durable media workers with per-job time, CPU, memory, archive-depth, and decompression limits; current processing uses API worker threads and in-process automation workers.
- Shared rate limiting and job coordination for multiple processes/replicas.
- MFA, account recovery, organization policy, administrator lifecycle, and session management review.
- TLS termination, secure headers, managed secret storage/rotation, dependency and container scanning, and a tested incident response plan.
- Production database authorization, encryption-at-rest controls, encrypted off-host backups, restore drills, retention rules, and independently preserved custody checkpoints.
- Independent application security review, adversarial upload/parser testing, fuzzing, and load tests.
- Institutional review of data rights, lawful basis/consent, retention and deletion rules, and the empty project `LICENSE`.
- Human factors evaluation of false alarms and misses. The call-screening outputs do not verify a caller or establish fraud.

## Release checklist

- [ ] Set unique secrets from the managed secret store; verify no secrets appear in source, logs, or frontend bundles.
- [ ] Restrict CORS and inbound network access; require HTTPS.
- [ ] Test user/case/evidence authorization with negative API cases.
- [ ] Test upload limits, malformed media, parser timeouts, and decompression limits in the isolated worker design.
- [ ] Verify database migration, encrypted backup, and restore on a separate host.
- [ ] Independently retain chain checkpoints and trusted signing-key fingerprints.
- [ ] Confirm dataset rights and model provenance with a reviewer.
- [ ] Review current [project status](FINAL_PROJECT_STATUS.md) and do not make unsupported model or production claims.
