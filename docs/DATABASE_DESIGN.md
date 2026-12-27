# Database Design

## Engine and initialization

The local demonstration database is SQLite at `database/deepguard.db`, configurable with `DEEPGUARD_DATABASE_URL`. `backend/app/database/database.py` defines the SQLAlchemy engine and session dependency. Startup applies the checked-in Alembic chain. Revisions `0001`–`0008` add the baseline, case access/archive, chat history/idempotency/consent/reply links, private assistant memories, and automation jobs. Revision `0009_finding_reviews` adds append-only examiner finding reviews. Migration tests cover fresh and existing-schema upgrades.

## Tables

| Table | Purpose | Key relationships and indexes |
|---|---|---|
| `users` | Analyst identity, Argon2 hash, role, active state and timestamps | Unique/indexed username; unique email |
| `cases` | Investigation number, title, description, status, priority and owner | Owner foreign key/index; unique/indexed case number |
| `case_members` | Per-case examiner access: `analyst` (contribute) or `reviewer` (read only) | Unique case/user pair; case, user, and grantor foreign keys |
| `analyses` | Modality, original filename/hash, prediction/risk fields, raw result JSON and case | Nullable case foreign key/index; hash index |
| `audit_logs` | User actions and resource references | User foreign key/index; created timestamp |
| `revoked_tokens` | JWT `jti` revocation until token expiry | Token ID primary key; indexed user and expiry |
| `evidence_items` | Evidence identity, modality, uploader, acquisition metadata, hash and private relative paths | Evidence ID primary key; case, analysis, uploader and hash indexes; unique analysis link |
| `chain_of_custody_events` | Ordered, hash-linked custody events | Unique `(chain_key, sequence_no)`; event, previous-event, case, evidence, actor indexes |
| `forensic_reports` | Immutable report JSON, PDF paths and hashes | Report ID primary key; case, generator and generated-time indexes |
| `finding_reviews` | Append-only examiner decision, rationale, reviewer snapshot and hash for a specific stored finding | Review ID primary key; case, evidence, analysis, finding, reviewer, created-time and review-hash indexes |
| `chat_conversations` | Conversation owner, optional case link, title and timestamps | Owner, case and update indexes |
| `chat_messages` | User and assistant text, generation status, evidence references, provider-consent audit, retry key and reply link | Conversation index; unique per-conversation client key; assistant reply-link index; messages cascade on conversation deletion |

## Entity relationships

```text
User 1 ── * Case 1 ── * Analysis
  │           │          │
  │           ├─ * CaseMember * ── 1 User
  ├─ * AuditLog│          └─ 0..1 Evidence
  ├─ * Evidence│
  ├─ * CustodyEvent        Case 1 ── * Evidence
  ├─ * RevokedToken         Case 1 ── * CustodyEvent
  └─ * ForensicReport       Case 1 ── * ForensicReport
```

`Evidence.normalized_result_json` stores the common result snapshot for the evidence item. `Analysis.result_json` preserves the modality engine response. `ForensicReport.report_json` stores the case snapshot at generation time. The PDF and JSON files live in the private evidence vault and are exported only after ownership and SHA-256 checks.

`ChatConversation.owner_id` always identifies the creator, even when `case_id` points to a shared case. Every chat route checks conversation ownership; case-linked operations also re-check current case access. `ChatMessage.attachments_json` stores evidence references, not file bytes. `tool_calls_json` records the read-only tool name, outcome and returned evidence ID without provider arguments. `client_message_id` makes client retries idempotent within a conversation, and `reply_to_message_id` provides a stable link for replaying a stored assistant turn. `provider_consent` records explicit consent for each message sent to a remote provider. Deleting a conversation cascades to its messages; evidence, analysis and case records are preserved. Chat revisions are forward-only so an application rollback does not drop conversation history or consent records.

`FindingReview` snapshots the original finding, source hash, examiner identity/name, decision, correction, rationale, timestamp, and review hash. Review endpoints require case write permission to append a decision; authorized reviewers can read history. A review adds a custody event and appears in case reports/packages. It does not overwrite the original model output. The hash detects modification relative to a trusted snapshot; it is not an external signature or checkpoint.

## Deliberate scope limits

There are no separate relational `findings`, `model_versions`, or `fusion_results` tables; those values are persisted within normalized JSON/report snapshots. Administrators are provisioned by a trusted local operator rather than a public registration flow. Use SQLite only for local demonstration; production use needs a supported server database, encrypted backups, retention controls and access policies. `scripts/backup_database.py` encrypts/verifies/restores local SQLite snapshots and data files, but does not supply managed keys, off-host storage or server-database backup tooling.
