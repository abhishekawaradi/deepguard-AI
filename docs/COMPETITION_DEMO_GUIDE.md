# DeepGuard AI — Reproducible Demo Guide

This is a demo script for the current academic prototype. It does not claim independent validation, forensic certification, or production readiness. Use only synthetic, consented, or otherwise authorized evidence. No screenshots are included here because a genuine capture must come from a successful run of this build.

## Prepare the demo machine

1. Follow [Installation](INSTALLATION.md) and [Submission Runbook](SUBMISSION_RUNBOOK.md).
2. Start the backend and frontend with `run_windows.bat`; confirm `/health` responds.
3. If showing the local assistant, start the configured Ollama model. If showing speech, install the local Whisper files using the setup script and verify the local voice status.
4. Sign in with a demo account and create a clearly named synthetic training case. Do not use real personal/case data on stage.
5. Before presenting, run the examiner-review API test suite and manually exercise the screen-reader/keyboard workflow on the presentation machine. The automated browser suite could not launch in this environment because its Chromium binary is absent.

## Three-minute flow

### 1. Case and evidence integrity (30 seconds)

Open a demo case and explain that supported uploads preserve a private original, record SHA-256, analyze a separate working copy, and attach analysis/custody history to the case. Show the evidence ID, hash, modality, and report limitations. Do not interpret the hash as proof that the media itself is authentic.

### 2. Synthetic scam triage (45 seconds)

In **AI Automation**, choose **Run Live Demo Scenario**. This route generates a synthetic QR/phishing notice image plus synthetic text/URL and submits them to the existing analysis pipeline. Show the actual job stages, status, returned case/evidence references, and findings that the running backend produced. If the run fails or a stage is unavailable, show that status as-is; do not replace it with a prepared success screen. The generated scenario is not an independent benchmark and must not be counted as model-evaluation data.

### 3. Assistant evidence lookup (35 seconds)

Ask a case-linked question whose answer is present in the demo case, for example: “Which evidence records have analysis results in this case?” Open the returned evidence references and compare the answer to the stored report. Then ask for a fact that is not in the case and demonstrate that the assistant should report insufficient evidence. The assistant uses retrieval and prompt constraints; it is not fine-tuned and has no completed examiner-reviewed accuracy benchmark.

### 4. Examiner review and report (40 seconds)

Open an actual stored finding. Accept, reject, or correct it with a written rationale. Show the reviewer/time/history entry and explain that the source model output stays unchanged. Generate the case report or ZIP package. If package signing is configured, verify it against a separately trusted public key; otherwise state that the package is unsigned. Do not claim external custody anchoring unless a checkpoint was actually preserved outside the database.

### 5. Optional live-call screen (30 seconds)

Use a consented test call or synthetic playback. Click **Monitor shared call audio**, select the call tab/window in the browser share prompt, and explicitly enable audio. Video frame screening is separate opt-in. Show the persistent **“Experimental – Not independently validated.”** status, processing-time readout, and stop control. Explain that a warning is an uncalibrated cue, an absence of warning does not prove genuineness, audio/video is sent to the configured DeepGuard backend, and the prototype can miss synthetic media or flag genuine media. It does not identify callers or automatically label anyone fraudulent.

## Other supported demonstrations

- Image/audio/video/APK/text/URL/provenance routes can be shown with authorized sample files. Record the actual output, source evidence ID, uncertainty, and limitations. Do not state expected class labels as model facts unless the fixture has a verified ground-truth record.
- The local voice assistant can transcribe a short, consented utterance for user review before sending and speak a reply with local Windows speech synthesis. Availability depends on the local Whisper model and Windows speech runtime.
- The Explainability lab displays recorded prototype metrics and calibration status. Clearly explain that the small image/audio results have provenance or leakage limitations documented in their evaluation reports.

## Claims to avoid

- “Competition-winning”, “production-ready”, “100% accurate”, “proves a deepfake”, or “detects that a caller is fraudulent.”
- Treating raw model probabilities, a successful demo run, or a hash match as forensic certainty.
- Calling the automation a validated multi-agent system or a deployed SOAR response without evidence of those separate guarantees.
- Presenting synthetic demo fixtures as real incidents or as measured test-set samples.
- Claiming all processing is offline if an external provider or remote service has been configured. The default assistant can use local Ollama; voice/call audio is sent to the configured DeepGuard backend.

## Capture real screenshots after rehearsal

Capture the running app only after the corresponding action succeeds. Preserve the UI's warning/uncertainty state and do not edit result text, evidence IDs, or metrics. Record the application version, demo fixture provenance, and which backend was used with each screenshot. Add the captures to the presentation materials only after verifying that they contain no credentials or real personal data.
