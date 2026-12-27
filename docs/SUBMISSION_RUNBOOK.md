# DeepGuard AI — Submission and Demo Runbook

## What the voice assistant does

DeepGuard voice mode is a local, review-before-send workflow:

1. The analyst explicitly starts a microphone recording in the chat workspace.
2. The browser records up to 60 seconds of mono audio and stops after silence or when stopped manually.
3. The authenticated API validates the WAV and runs the configured local whisper.cpp executable. Temporary audio is deleted when transcription finishes.
4. The transcript appears in the chat composer. The analyst can review or edit it before sending.
5. The local Ollama model answers using the existing conversational forensic assistant. No canned answer is substituted when the provider fails.
6. The answer can be played with local Windows speech synthesis. Continuous voice is opt-in and each new transcript still waits for review.

This is sequential transcription → text generation → speech synthesis. It is not real-time speech-to-speech. Voice audio and chat data are processed by the configured DeepGuard backend; use a local backend and synthetic or authorized evidence for the demo.

## One-time Windows setup

Run PowerShell from the project root. Install the local CPU Whisper runtime and model with the pinned, SHA-256-verified installer:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup_voice_windows.ps1
```

Start Ollama from the Start menu, or run `ollama serve` in a separate terminal if its local service is not already running. Confirm its endpoint and models:

```powershell
Invoke-RestMethod http://127.0.0.1:11434/api/tags
ollama list
```

The project example uses the locally verified `llama3.2:3b` model. Pull it if it is not listed:

```powershell
ollama pull llama3.2:3b
```

The private project-root `.env` for this workspace is already set to `llama3.2:3b`, and that model completed a live local generation check. If you choose another installed local model, set `DEEPGUARD_AI_MODEL` to its exact tag and keep `DEEPGUARD_AI_PROVIDER=ollama` plus `DEEPGUARD_AI_BASE_URL=http://127.0.0.1:11434`. Do not add or commit paid-provider credentials. Restart the backend after editing `.env`.

## Launch and perform the live check

First run the local dependency smoke check from the project root:

```powershell
.\.venv\Scripts\python.exe .\scripts\check_local_assistant.py
```

It sends one synthetic `OK` prompt to the configured local model and reports local transcription/TTS readiness. On 2026-12-01, the check passed with Ollama `llama3.2:3b`, local whisper.cpp assets and Windows speech. It does not send case or conversation content. Then launch both app services:

```powershell
.\run_windows.bat
```

Open `http://127.0.0.1:5500` in Chrome or Edge and create/sign into an analyst account. Then:

1. Confirm the voice status reports local transcription and Windows speech readiness. The authenticated routes are `GET /api/chat/voice/status` and `POST /api/chat/voice/transcribe`; provider diagnostics are `GET /api/chat/diagnostics` and explicit `POST /api/chat/diagnostics/check`.
2. Select **Test AI connection** and confirm Ollama and the configured model are available.
3. Start a new personal conversation and ask a short question such as “Explain why a hash match does not establish authorship.”
4. Confirm the answer separates integrity from authenticity and does not claim a forensic conclusion.
5. Click **Voice input**, allow microphone access, speak one short sentence, and wait for the transcript to appear.
6. Review or edit the transcript, then send it. Confirm the model answers in the same conversation.
7. Click **Speak** on the answer or enable **Speak replies** to test local Windows audio output.
8. Stop voice and confirm the microphone is released.

### Optional live-call warning demo

During a browser-based call, click **Monitor shared call audio**, select the call tab/window, and enable audio sharing in the browser chooser. Audio screening takes about four seconds to produce the first result and then updates every two seconds. Optional video screening requires checking **Also screen shared call video frames** before starting; it samples a face crop every three seconds. Both are experimental, uncalibrated warning cues. Demonstrate only with a controlled, consented sample; a warning is not proof of AI generation and a low score is not proof of a genuine caller. Stop the monitor after the demonstration. It does not attach to a regular phone line.

If `/api/chat/diagnostics/check` or `/api/chat/voice/status` returns 404, the running API process is serving an older or different application build. Stop that process, launch `run_windows.bat` from this project root, and hard-refresh the browser. Confirm both paths appear in `http://127.0.0.1:8000/openapi.json` before retrying.

Use a microphone and speakers/headphones. `127.0.0.1` is a secure browser origin for microphone access; opening `index.html` as a `file://` URL is not supported.

If the voice status reports missing Windows speech synthesis, install a speech voice in **Settings → Time & language → Speech** and rerun the live check. The app disables voice controls when their required local component is unavailable.

## Submission verification

From the project root:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -p "test_*.py"
cd frontend
npm run test:e2e
```

The automated suites mock providers and browser APIs. A separate local TTS-to-Whisper round trip passed on this PC, but browser microphone capture was simulated by Playwright. During the presentation, record a live microphone transcription and speaker playback check; do not describe the mocked browser test as a live microphone demonstration.

## What to say about limitations

- The multimodal detector is an academic prototype. The saved image/audio metrics are small, weak or incompletely audited, uncalibrated, and not independent external validation.
- URL and some text/APK/provenance paths use heuristics or static indicators; they do not prove maliciousness or authenticity.
- Voice input requires the installed local model and executable, microphone permission, and a local backend. Text chat remains available if speech setup is missing.
- Live call screening shares only user-selected browser call audio, uses an uncalibrated prototype classifier and is not validated against real-time call codecs. It can miss synthetic audio or warn on genuine audio; it cannot verify caller identity.
- A generated assistant response is an investigative aid grounded in saved records, not a validated detector result, expert opinion, or legal conclusion.
- The project is suitable for a controlled academic demonstration, not a production forensic deployment.
