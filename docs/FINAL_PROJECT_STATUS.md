# DeepGuard AI — Final Project Status

**Review date:** 2026-12-12  
**Project status:** functioning local academic prototype; **not competition-ready as a validated detector or production service**.

## Current architecture and working scope

DeepGuard combines a static HTML/CSS/JavaScript examiner workspace, a FastAPI backend, SQLAlchemy/Alembic persistence, a local SQLite demo database, a private evidence vault, modality-specific Python analysis modules, case reports, and an optional local Ollama/Whisper/Windows speech assistant. It includes evidence uploads and SHA-256 hashes, normalized observations/uncertainty, case access controls, hash-linked custody events, URL/text/image/audio/video/APK/provenance analysis routes, fusion/automation, chat, local voice, and experimental browser-shared live-call screening.

The default configuration can run locally without a paid API. A separately configured hosted chat adapter requires explicit per-message consent. The call monitor sends explicitly shared media to the configured DeepGuard backend, which may be remote if the operator configures it that way.

## Implemented in this work

- Read-only dataset duplicate/quality audit commands, source/speaker-group candidate split builders, per-file manifests, provenance registry, and documented limitations. The builders preserve originals and keep rights marked unverified.
- Examiner-reviewed assistant grounding schema/scorer. The evaluator returns null metrics when there are no reviewed records.
- Append-only examiner finding review records with accept/reject/correct actions, written rationale, reviewer/time snapshot, source-finding hash, API access control, disagreement summary, custody event, report/ZIP inclusion, and unchanged original AI output.
- Optional Ed25519 case-package manifest signatures; private signing key path must be outside the repository, and signature verification requires a separately trusted public key.
- AES-256-GCM encrypted local SQLite backup/verify/restore utility with entry hashes, authenticated decryption, path/symlink checks, and restore into a new or empty directory.
- Live-call audio and sampled-video outputs report server processing time. UI warnings retain **“Experimental – Not independently validated.”** Media is sent only after browser share consent; video is a separate opt-in; no call recordings are persisted by these routes.
- LiveShield session persistence, per-session hash-linked detector events, case association, evidence linking, JSON report export, frame capture metadata, examiner interpretation, and a Chrome extension launcher. The extension opens the browser workspace; it is not a direct tab-capture bridge. Native DeepGuard WebRTC calling and lip-sync/temporal detection remain absent.
- Server-generated review alerts after repeated high uncalibrated model signals, stored as related hash-linked event references.
- The pasted LiveShield run was diagnosed: OpenCV face-cascade XML was absent although the ResNet18 weights loaded. Added explicit detector diagnostics, a one-time official-source cascade setup script, clearer no-alert/inconclusive displays, and accurate stopped-state indicators. The cascade download itself still must be run on the demo machine.
- LiveShield API, architecture, integration, browser support, model evaluation, security, testing, and limitations documentation.
- Operations documentation for deployment, security, backup/restore, API review routes, demo and final status.

## Validation status by project phase

| Area | Status | Evidence and remaining gate |
|---|---|---|
| Dataset provenance and rights | Documented; rights unresolved | Registry lists local counts and upstream references. Local file lineage/permissions are unverified. Do not redistribute bundled datasets or weights until a rights holder confirms terms. Root `LICENSE` is empty. |
| Cleaning and leakage audit | Implemented; candidate splits only | 640 media paths audited; 200 exact image duplicate groups and 12 filename-derived source IDs cross the current image splits. Image candidate (seed 42) groups were structurally disjoint under the recognized filename rule: train 140, validation 20, test 40. Audio candidate groups are speaker-disjoint but 17 attack IDs still cross splits. Video files are not yet decoded by the quality checker. |
| Image model | Needs independent evaluation | Recorded test: 30 images, accuracy 56.7%, fake precision 60%, fake recall 40%, F1 48%, FPR 26.7%, FNR 60%, AUC 0.453; Wilson accuracy interval 39.2–72.6%. Existing split has source-ID overlap; metrics are leakage/selection limited and uncalibrated. No retraining was performed. |
| Audio model | Needs independent evaluation | Recorded artifact: 20 selected samples, accuracy 85%, fake precision 88.9%, fake recall 80%, F1 84.2%, FPR 10%, FNR 20%; Wilson accuracy interval 64.0–94.8%. The selected test identities and source-disjoint reproduction are missing; no codec/noise/accent or call-condition study exists. No retraining was performed. |
| Live-call screening | Experimental; operational performance unvalidated | Explicit browser share/audio consent, separate video opt-in, stop handling, bounded windows/frames, and server processing-time reporting exist. No consented real-call/synthetic-call benchmark, latency distribution, false-warning/miss analysis, browser/device/codec coverage, or independent validation was run. It cannot identify callers or prove authenticity. |
| Assistant grounding | Infrastructure implemented; benchmark absent | Authorized read-only case/evidence lookup and citation IDs are available. The reviewer set currently contains 0 records; `evaluation/results/assistant_grounding_metrics.json` is `INSUFFICIENT_REVIEWED_DATA`, all metrics null. Prompt/RAG changes are not model training and do not guarantee answers. |
| Competition demo | Synthetic route and workflow documented | Automation can generate a synthetic QR/phishing image plus synthetic text/URL and pass it through the actual current pipeline. This is not an independent benchmark. No genuine screenshots were captured during this pass. Audio/video/APK sample workflows still require clearly labeled authorized fixtures and successful rehearsal. |
| Examiner review | Implemented; backend/API path tested | Review migration is `0009_finding_reviews`; API captures immutable snapshots/reviewer/rationale/time/hash and exposes authorized history/disagreement, reports and case ZIP. Original AI findings are preserved. Current browser E2E could not verify the interactive workflow. |
| Evidence integrity/export | Implemented with limits | Original/working-copy SHA-256 and hash-linked custody events exist. Case exports can optionally use Ed25519 signatures. No independent custody checkpoint or institutional key ceremony was performed; final-event deletion is not detectable without such an external checkpoint. |
| Backup/restore | Local utility implemented/tested; production recovery incomplete | AES-256-GCM script supports local SQLite snapshot and evidence/storage/report files. It requires an externally stored key and uses OS temporary storage for authenticated decryption. No managed key store, off-host policy, PostgreSQL backup, or production restore drill exists. |
| Security/deployment | Local demo only | Case permissions, Argon2, token revocation, CORS allowlist, upload limits, and private artifact/evidence access exist. MFA/recovery, shared limiter, isolated durable workers/per-job resource budgets, managed production secrets, TLS deployment review, retention policy and independent security audit remain. Docker is not installed in this environment; the image was not built or tested. |
| Frontend/accessibility | Browser checks blocked | Browser UI and keyboard-operable controls exist in code, but this run did not test keyboard, screen-reader, mobile, browser compatibility, contrast, or live-backend UI behavior. |

## Checks actually run on 2026-12-12

- Backend: `python -m unittest discover -s backend\tests -p "test_*.py"` — **119 passed** in Python 3.13.7.
- Frontend/extension syntax: `node --check frontend\app.js`, `node --check frontend\modules\chat.js`, `node --check frontend\modules\liveshield.js`, and `node --check browser_extension\popup.js` — passed with Node.js 22.18.0.
- Python syntax: `compileall` for `backend/app`, `ai_engine`, `scripts`, `evaluation`, and `realtime` — passed.
- Assistant grounding evaluator — ran successfully but returned `INSUFFICIENT_REVIEWED_DATA` (0 reviewed records; all metrics null).
- Playwright: 12 scenarios, including a new LiveShield deep-link/canceled-share case, attempted with `PLAYWRIGHT_PORT=5501`; Chromium launch fails because the configured executable is missing (confirmed by a direct launch). Test bodies were **not executed**. The worker teardown stalled and the run was interrupted; no E2E pass is claimed. The initial default-port run also found port 5500 already occupied by the user's frontend.
- Docker clean-image build, accessibility tests, live microphone/call testing, external-model evaluations, and deployment tests — **not run**. Docker is unavailable in this environment; Chromium is not installed.

The backend suite uses local fixtures, isolated databases, and mocked analysis/provider calls where noted in [Testing](TESTING.md). A passing route test is not evidence of scientific accuracy, parser safety under attack, or live-call performance.

## Required before calling this competition-ready

1. Verify actual dataset origin, licenses/consent and model-weight redistribution rights; resolve the project license.
2. Repair source/attack leakage, freeze rights-cleared splits, reproduce baselines, and run independent source-disjoint image/audio evaluations with error analysis and appropriate clustered uncertainty.
3. Collect examiner-labeled assistant questions and score citations, unsupported claims, evidence coverage and abstentions; preserve privacy and reviewer agreement evidence.
4. Validate live-call behavior using consented representative recordings across speakers, accents, codecs, devices and noise; report latency, false warnings and misses. Keep the feature experimental until independently validated.
5. Install the matching Playwright Chromium browser on the presentation machine, run all E2E flows, and manually review keyboard/screen-reader/mobile/accessibility behavior.
6. Capture genuine screenshots only after successful runs. Rehearse model failures and explain limitations; do not promise detection certainty.
7. For any real deployment, add isolated durable workers, shared rate limits, MFA/recovery, TLS, managed keys, supported database backups, retention controls, production image testing and independent security review.

## Read next

[Competition readiness plan](COMPETITION_READINESS_PLAN.md) · [Completion matrix](COMPLETION_MATRIX.md) · [Dataset provenance](DATASET_PROVENANCE.md) · [Demo guide](COMPETITION_DEMO_GUIDE.md) · [Production deployment](PRODUCTION_DEPLOYMENT.md) · [Security checklist](SECURITY_CHECKLIST.md) · [Backup/restore](DATABASE_BACKUP_AND_RESTORE.md)
