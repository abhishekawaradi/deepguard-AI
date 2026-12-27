# Database Backup and Restore

## Scope

`scripts/backup_database.py` creates a local encrypted backup containing a consistent SQLite online snapshot plus files from the evidence vault, `storage/`, and `reports/` when present. The archive uses AES-256-GCM authentication/encryption and includes SHA-256 hashes for each payload entry. It rejects symlinks and unsafe paths. Restore verifies authentication and every manifest hash before extracting regular files into a new or empty destination; it does not overwrite a live application tree.

The script currently supports SQLite only. It does not include `.env`, JWT secrets, AI provider credentials, Whisper/model weights, or external Ed25519 signing private keys. Back these up separately through the organization’s secret/key-management process. Backups and keys must be stored separately.

## Create a key

Generate a random key once:

```powershell
 .\.venv\Scripts\python.exe .\scripts\backup_database.py key
```

Store the printed 64-character hexadecimal value in a password manager or managed secret store with access limited to backup operators. Do not commit it, paste it into this document, or put it in shell history. If lost, encrypted backups cannot be recovered. If compromised, rotate to a new key and create fresh backups.

For one command session, retrieve the key from the approved secret store and set it in the environment:

```powershell
$env:DEEPGUARD_BACKUP_KEY_HEX = '<64-character value retrieved from the secret store>'
```

## Create and verify

```powershell
 .\.venv\Scripts\python.exe .\scripts\backup_database.py create D:\DeepGuardBackups\deepguard-2026-12-12.dgbak
 .\.venv\Scripts\python.exe .\scripts\backup_database.py verify D:\DeepGuardBackups\deepguard-2026-12-12.dgbak
```

Keep the encrypted archive off the application disk. Verify each backup after creation and periodically run a restore drill on an isolated machine. The verifier decrypts into the operating system temporary directory before it can authenticate and inspect the archive. Use a machine with restricted/encrypted temporary storage and do not run restore on a shared host. Temporary files are removed after use; secure erasure is not guaranteed.

## Restore drill

Restore only to a new/empty staging directory:

```powershell
 .\.venv\Scripts\python.exe .\scripts\backup_database.py restore D:\DeepGuardBackups\deepguard-2026-12-12.dgbak D:\DeepGuardRestore\drill-2026-12-12
```

Inspect the resulting `database/deepguard.db`, `database/evidence_vault/`, `storage/`, and `reports/`. Verify evidence hashes and reports using the application’s forensic verification routes/tools. Rehearse database migration and application startup against this restored copy before promoting it. Never point the restore command at the live project directory: it refuses a non-empty destination.

## Production requirements not supplied by this script

- Off-host, access-controlled storage and retention/rotation policy.
- Database-native backup tooling and point-in-time recovery for PostgreSQL or another server database.
- Secret-store integration rather than manually exporting a key to a process environment.
- Independent restore drills, recovery time/objectives, audit records, and deletion policy.
- Verification of Docker named-volume backups. Compose volume snapshots must be taken consistently and include database, evidence, storage, and reports together.

Case-package Ed25519 signing is a separate feature from backup encryption. See [forensic package verification](API_DOCUMENTATION.md) and [security checklist](SECURITY_CHECKLIST.md).
