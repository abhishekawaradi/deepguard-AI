# LiveShield security and privacy

## Capture and transport

- Browser media is requested only after the examiner clicks start. Browser permission dialogs remain authoritative.
- The examiner attests authorization and acknowledges that selected live media is transmitted to the configured DeepGuard API. Configure the backend locally or use an approved trusted endpoint; the app does not force localhost.
- WebSocket origins are checked against `DEEPGUARD_CORS_ORIGINS`; socket authentication validates token, active user, token revocation, session ownership, enabled modality, and case access.
- Audio windows, JPEG frames, and temporary face/audio working files are processed in memory or temporary directories and are not stored by the live routes. Model outputs and event metadata are persisted. Uploaded recordings follow the evidence vault retention policy and are not covered by live-stream no-retention wording.

## Access and integrity

- Session creation requires a writable case when a case is supplied. Owners control stop; authorized case collaborators can read case-linked session records; case write permission is required for evidence linking and examiner review.
- Evidence linking checks uploader ownership, modality, analysis/evidence association, and case consistency.
- Each event is hash-linked to its predecessor. This detects modifications or ordering problems in the examined database snapshot. Without external anchoring, it cannot detect deletion of a final suffix by itself.
- Exports include event hashes and report limitations, not raw call media.

## Operational limits

The current live stream uses the existing in-process FastAPI WebSockets and model code; it is not a hardened multi-tenant media service. There is no distributed queue, shared rate limiter, durable worker, per-customer resource isolation, external key/checkpoint service, production retention/deletion workflow for model outputs, formal threat model, penetration test, or cross-process active-session coordinator. Secure production deployment needs TLS, managed secrets, scoped retention, monitored worker/resource limits, abuse controls, and independent security review.

Do not use LiveShield to secretly record calls or bypass encryption, protected media, browser controls, consent requirements, or platform rules. See [browser support](LIVESHIELD_BROWSER_SUPPORT.md) and [limitations](LIVESHIELD_LIMITATIONS.md).
