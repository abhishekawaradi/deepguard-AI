# LiveShield integration guide

## Start locally

1. Run `powershell -ExecutionPolicy Bypass -File .\scripts\setup_liveshield_face_cascade.ps1` once for the OpenCV frontal-face XML, then start the existing backend and frontend using the repository's Windows run instructions in [INSTALLATION.md](INSTALLATION.md). The image model checkpoint and this separate face-detection asset are different files.
2. Sign in to the DeepGuard workspace and open the **LiveShield** tab. The extension can open `http://127.0.0.1:5500/?panel=liveShieldPanel` for convenience.
3. Optionally choose a writable case. Select **Select a call tab/window** or **My camera and microphone**. For local devices, choose the camera and microphone when the browser exposes device labels; otherwise use the system default.
4. Confirm authorization and read the disclosure. Start analysis and choose a browser surface using the native browser picker. Enable shared audio in the picker when supported.
5. The preview and detector connection states are separate. “No strong signal” applies only to the analyzed samples and is not a genuine-call finding. Stop analysis to release tracks and close sockets. Export the JSON session report or append an examiner note.

## Existing DeepGuard call integration

There is no native DeepGuard WebRTC call product to integrate at present. A future authorized call UI can pass its `MediaStream` to `window.DeepGuardLiveShield.attachMediaStream(stream)` after the examiner opens LiveShield and checks the consent boxes. LiveShield clones the tracks so stopping analysis does not stop the original call. The calling UI must still own signaling, peer connections, ICE servers, reconnection, and participant consent. Incoming remote streams should be attached only when the call's authorization policy permits it.

## Third-party calls

The extension is a workspace launcher, not a direct stream-capture extension. The examiner opens the third-party call in a browser tab, opens LiveShield, then selects that tab in Chrome's sharing prompt. The browser/OS may omit audio, and some services use protected media or do not expose a usable stream. Do not inject into platform internals or bypass access controls. See [browser support](LIVESHIELD_BROWSER_SUPPORT.md).

## Uploaded recording path

The offline recording flow uses DeepGuard's existing `/api/video/upload`. The original is kept in the evidence vault and gets its normal hash/report. The resulting analysis and evidence identifiers are linked to an `uploaded_recording` LiveShield session. Live media no-retention disclosure does not apply to uploaded evidence; the UI explicitly distinguishes the two.

## Integration status

Implemented: permission-gated browser capture, sampled live inference, session lifecycle, case association, event-chain export/verification, evidence linking, examiner review, and the extension launcher handoff.

Not implemented: native call/signaling, direct Chrome `tabCapture` pipeline, real third-party service adapters, face tracking/landmarks, lip-sync, temporal fusion, calibrated risk, or operational validation. Do not claim these as completed features.
