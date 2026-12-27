# LiveShield architecture

LiveShield is an experimental module in the existing DeepGuard browser workspace and FastAPI service. It reuses the existing image and audio analysis paths, authentication, case access, evidence vault, and database. It does not create a video-call service.

## Data flow

1. An examiner selects a browser tab/window/screen with `getDisplayMedia()` or chooses camera and microphone devices with `getUserMedia()`. The browser presents its own permission UI. The examiner must check the authorization and processing disclosure boxes first.
2. The browser starts an authenticated LiveShield session, optionally linked to a writable case. Consent attestation, source, enabled modalities, model versions, and event metadata are persisted.
3. The browser samples a 640-pixel-wide JPEG no more than once every three seconds and sends it to the existing `/api/video/live/ws` WebSocket. The backend detects faces with OpenCV Haar, crops the largest detected face, and runs DeepGuard's existing image classifier.
4. The browser resamples shared audio to mono 16 kHz PCM16, sends bounded chunks to `/api/audio/live/ws`, and the backend applies the existing audio classifier to rolling four-second windows every two seconds.
5. Actual server model outputs, connection events, client-reported frame timestamps/drop counts, examiner reviews, and a server-generated alert after two consecutive high raw signals are appended to a per-session SHA-256 event chain and streamed back to update the timeline. Alerts remain uncalibrated prompts for review. Raw live frames/audio are not saved by these routes. The browser releases tracks and sockets when stopped or when a shared track ends.
6. The examiner can export a JSON report, associate uploaded video evidence, and append a written interpretation. Original uploaded video follows DeepGuard's normal evidence-vault retention behavior.

## Boundaries

- `window.DeepGuardLiveShield.attachMediaStream(stream)` is an integration hook for a future DeepGuard WebRTC caller. No native DeepGuard call service or signaling/ICE/STUN/TURN stack exists in this repository today.
- The Chrome Manifest V3 extension opens LiveShield. It does not call `chrome.tabCapture` and does not move media itself. The app's browser share chooser is the authorized capture path.
- Face count is frame-local. There is no face identity, landmark extraction, tracking, temporal manipulation analysis, lip-sync analysis, or calibrated multimodal risk fusion.
- Audio sampling uses `ScriptProcessorNode` and canvas sampling runs from the UI thread; there is no worker-based queue or GPU scheduling.
- The event hash chain detects changes/reordering in the available database snapshot. Without an independent checkpoint it cannot prove that the final event was not deleted.
- Live model outputs and thresholds are uncalibrated. The dashboard deliberately has no “genuine” or “fraud confirmed” state.

## Main components

| Component | Implementation |
|---|---|
| UI | `frontend/modules/liveshield.js`, `frontend/index.html`, `frontend/style.css` |
| Browser media | `MediaDevices.getDisplayMedia/getUserMedia`, canvas frame sampling, Web Audio API |
| Extension handoff | `browser_extension/popup.*`; opens the app with `?panel=liveShieldPanel` |
| Live video model | `realtime/camera_detector.py` + existing image classifier |
| Live audio model | `ai_engine/audio/live_detector.py` + existing audio classifier |
| API/session/events | `backend/app/api/liveshield.py`, `backend/app/services/liveshield_service.py` |
| Streaming transport | Existing authenticated audio and video WebSockets |
| Persistence | `LiveShieldSession`, `LiveShieldEvent`, Alembic revision `0010_liveshield_sessions` |
| Evidence | Existing `/api/video/upload` and evidence-vault paths, linked by evidence and analysis IDs |

See [integration](LIVESHIELD_INTEGRATION.md), [API](LIVESHIELD_API.md), [security](LIVESHIELD_SECURITY.md), and [limitations](LIVESHIELD_LIMITATIONS.md).
