# LiveShield limitations

LiveShield is an experimental browser media triage prototype. It must not be represented as a validated detector, caller-authentication system, fraud decision, or forensic conclusion.

## Implemented now

- Permission-gated webcam/microphone or browser surface sharing with a visible preview and stop/release controls.
- Sampled JPEG face-crop analysis through the existing image classifier and rolling audio-window analysis through the existing audio classifier.
- Authenticated WebSocket streams, bounded messages, status/error reporting, session persistence, case association, linked uploaded-video evidence, JSON report, and append-only examiner review.
- Hash-linked event records and verification of the supplied event snapshot.
- Chrome Manifest V3 popup handoff to the LiveShield workspace.

## Not implemented or validated

- No native DeepGuard calling app, WebRTC peer connections, signaling, STUN/TURN, incoming-call integration, or reconnection service exists. `attachMediaStream()` is only an integration hook.
- Extension does not use `chrome.tabCapture`; it opens the workspace, and capture still requires the browser's user-selected sharing prompt. Not all platforms expose audio/video.
- No face landmarks, persistent tracking, identity match, mouth-motion analysis, temporal artifact detector, lip-sync scoring, or packet/network synchronization adjustment.
- No calibrated probability, validated combined risk score, green/confirmed-genuine outcome, or red/confirmed-fraud outcome. Modalities are not fused.
- No independent or representative call dataset, external scientific validation, operating-point selection, false-alarm/miss estimate, or end-to-end latency benchmark is available.
- Server processing time is not end-to-end time. Browser/client-reported frame timestamp and drop counts are not trusted evidence of source time or frame completeness.
- Browser audio currently uses `ScriptProcessorNode` callbacks and video uses canvas sampling on the UI thread. There is no AudioWorklet/worker queue, GPU scheduling, or adaptive frame-drop controller in this prototype.
- Existing models may be unavailable when weights/dependencies are missing. A failed model must yield unavailable/inconclusive status, not a fallback prediction.
- OpenCV 5 wheels in this environment do not include the Haar cascade XML file. Run `scripts/setup_liveshield_face_cascade.ps1` or configure `DEEPGUARD_FACE_CASCADE_PATH`; until then, LiveShield video face detection correctly reports `FACE_DETECTOR_UNAVAILABLE` even if the ResNet18 checkpoint exists.
- No production-grade distributed queue, multi-instance session coordination, retention controls for all derived records, independent chain checkpoint, penetration test, or deployment certification.

## Correct interpretation

“No strong signal” means only that the current uncalibrated model did not exceed its configured heuristic threshold on the analyzed sample. It does not establish that a call or person is genuine. “Potential signal” is a prompt for corroboration and examiner review, not proof of manipulation. Missing audio/video, low-quality media, and model errors must remain inconclusive.

Keep the feature labeled **EXPERIMENTAL — NOT INDEPENDENTLY VALIDATED** until the evaluation gates in [model evaluation](LIVESHIELD_MODEL_EVALUATION.md) are met.
