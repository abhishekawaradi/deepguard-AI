# LiveShield API

All HTTP routes require the existing DeepGuard bearer token. Case-linked sessions use the existing case permission service. The live WebSockets require an allowed configured browser `Origin` and an authentication frame containing the access token. Use the server's `/docs` OpenAPI page for generated schemas.

## Session and review routes

| Method and path | Purpose |
|---|---|
| `POST /api/liveshield/session/start` | Start session after authorization/disclosure acknowledgement and browser grant; optional writable `case_id` |
| `GET /api/liveshield/sessions?case_id=...` | List owner sessions, or accessible sessions for a case |
| `GET /api/liveshield/session/{id}/status` | Read session metadata; case collaborators with access can read linked records |
| `POST /api/liveshield/session/{id}/stop` | Owner stops the session and records stop time |
| `GET /api/liveshield/session/{id}/events` | Return event sequence and hash-chain verification result |
| `GET /api/liveshield/session/{id}/report` | Return JSON report, events, linked evidence IDs, and limitations |
| `POST /api/liveshield/session/{id}/link-evidence` | Link an uploaded video analysis/evidence pair to the session |
| `POST /api/liveshield/session/{id}/review` | Append examiner decision/note, optionally linked to a session event |

Session start fields: `capture_source`, `audio_enabled`, `video_enabled`, `user_authorized`, `processing_disclosure_acknowledged`, `browser_capture_granted`, and optional `case_id`. Accepted sources are `browser_share`, `local_device`, `native_webrtc`, `chrome_extension`, and `uploaded_recording`. `native_webrtc` is currently an integration hook only; the Chrome extension is a launcher only. Live sources require a browser grant attestation. Uploaded recordings are video-only in the LiveShield wrapper and are stored using the standard evidence route.

Examiner review decisions: `potential_manipulation`, `no_indicator_in_samples`, or `inconclusive`. A note is required and capped at 2,000 characters. Reviews append to the event chain; they do not alter detector results.

## Live streams

- `GET /api/audio/live/ws`: authenticate with `{"type":"auth","token":"…","session_id":"…"}`. Send mono PCM16 binary chunks (up to two seconds each). The server analyzes rolling four-second windows with a two-second hop. Results include an uncalibrated raw model output and server processing duration.
- `GET /api/video/live/ws`: use the same authentication frame. Send `{"type":"frame_meta","captured_at_ms":<epoch-ms>,"dropped_frames":<integer>}` before a JPEG binary frame, at no more than the supported frame rate. Frame metadata is client-reported, not trusted time evidence. The server enforces a 512 KB frame limit and records model output and processing duration.
- Send `{"type":"stop"}` to either socket. The UI also calls the HTTP stop endpoint and releases the stream.
- For LiveShield sessions, each result includes its serialized `session_events` for live timeline updates. After two consecutive high uncalibrated modality signals on the same WebSocket, the server appends one `alert_created` event for that uninterrupted high-signal streak and includes its `alert_event_id` in the result. A non-high signal resets the streak. This is a review prompt, not a validated fraud or deepfake verdict. Use the events HTTP route to verify the complete stored chain.

The service stores model outputs and connection/session metadata, not live media bytes. A chain is verified against the event rows that remain in the database; `external_checkpoint` is `NOT_CONFIGURED` by default.

## Example review request

```json
{
  "decision": "inconclusive",
  "note": "Only sparse face crops were available; this does not support an authenticity conclusion.",
  "event_id": null
}
```

Error responses use normal FastAPI status and validation payloads. See [security](LIVESHIELD_SECURITY.md) and [integration](LIVESHIELD_INTEGRATION.md).
