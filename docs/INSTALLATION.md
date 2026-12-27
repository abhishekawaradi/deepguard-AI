# Installation Guide (Windows Local Demo)

## Requirements

- Windows 10/11. The checked-in local lock was exported from Python 3.13.7; use Python 3.13 for an exact local match. Python 3.11+ can resolve from the portable version ranges instead.
- Node.js 20 or newer is needed only for the frontend Playwright end-to-end tests.
- FFmpeg and the Tesseract OCR executable are optional system tools for supported media/OCR paths. Python packages do not install these executables.
- A compatible PyTorch/torchvision wheel for the machine. For a GPU build, use the official PyTorch installation selector and install the matching wheel before the remaining requirements.

The OCR Python package does not install the Tesseract executable. If `/health/detailed` reports `external_tools.tesseract` as `false`, install the Windows engine with WinGet:

```powershell
winget install --id UB-Mannheim.TesseractOCR --exact
tesseract --version
```

Open a new PowerShell window and restart the API after installation so it detects the executable. If Tesseract was installed to its default location but is still not found, add that directory to the current PowerShell session with `$env:Path += ';C:\Program Files\Tesseract-OCR'`, then verify `tesseract --version` again. UB Mannheim provides the Windows installer referenced by the package manifest.

## Optional Content Credentials inspection

Image provenance analysis can call the optional C2PA command-line tool. Download the Windows release from the [official c2patool project](https://github.com/contentauth/c2patool) and place `c2patool.exe` on `PATH`, or set `DEEPGUARD_C2PATOOL_PATH` to its full path before starting the API. The API still provides its metadata analysis when the validator is absent and reports `VALIDATOR_NOT_AVAILABLE`. Its C2PA call uses a temporary settings file with remote manifest and OCSP fetching disabled; trust is reported as `NOT_ASSESSED`.

## Fresh environment

Open PowerShell in the project root:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.lock
```

If PowerShell blocks activation, invoke the project's `python.exe` at `.venv\Scripts\python.exe` directly from the project root. For model-training dataset preparation, install the optional Hugging Face datasets dependency with `python -m pip install -e ".[training]"`.

`requirements.lock` pins the installed runtime dependency closure for Windows/Python 3.13.7. It is platform and accelerator specific. For Python 3.11, Linux, or a CUDA environment, install `requirements.txt` and regenerate a matching exact snapshot with `python scripts/export_runtime_lock.py` after the environment is verified. The Docker image uses the portable constraints; a clean container build has not been verified on this host.

For image training and dataset validation, set `DATASET_ROOT` to a directory containing `train`, `validation`, and `test` subdirectories. Each split must contain non-empty `fake` and `real` folders. If unset, the project uses `datasets` under the repository root. Example:

```powershell
$env:DATASET_ROOT = 'D:\DeepGuardDatasets\FaceForensicsSubset'
python ai_engine\dataset\validate_dataset.py
python ai_engine\training\train_deepfake.py
```

The bundled image files have source-video IDs in their filenames; audio files have source-family, speaker, attack, and subset fields in `datasets/audio/metadata.json`. They do not include verified licenses/source citations. Create non-destructive candidate splits with `evaluation/build_source_disjoint_split.py` and `evaluation/build_audio_source_disjoint_split.py`. Review and complete each generated `dataset_manifest.json` with source citations and verified terms before setting its rights fields to `VERIFIED`. The trainers enforce the manifest, sample hashes, and source/speaker disjointness and write candidate checkpoints under `output/models/`; they do not overwrite the live classifier. The current small evaluation files remain provisional and must not support deployment claims.

## Start the app

From the project root, start both local services together:

```powershell
.\run_windows.bat
```

Open `http://127.0.0.1:5500`; API docs: `http://127.0.0.1:8000/docs`; detailed readiness: `http://127.0.0.1:8000/health/detailed`.

Chat generation defaults to a local Ollama model. No AI API key or paid inference service is required. Create or edit the private project-root `.env` file; it is ignored by Git. If you already have one, add or change only the AI settings and preserve your other application values.

Open the private configuration file:

```powershell
notepad .env
```

Install [Ollama for Windows](https://docs.ollama.com/windows), start its local service, and download the model used by the verified local demo, `llama3.2:3b`. If the Ollama tray application has not started its service, run `ollama serve` in a separate terminal.

```powershell
ollama pull llama3.2:3b
ollama list
```

Use these settings in `.env`:

```text
DEEPGUARD_AI_PROVIDER=ollama
DEEPGUARD_AI_MODEL=llama3.2:3b
DEEPGUARD_AI_BASE_URL=http://127.0.0.1:11434
```

The sample application calls Ollama's native `/api/chat` endpoint and restricts it to loopback addresses. It does not fall back to a hosted model if Ollama or the selected model is unavailable. The backend still contains a legacy hosted text adapter for deployments that deliberately override the sample configuration; each such message requires explicit consent. For the zero-paid-API setup, keep the sample provider set to `ollama`. The **Test AI connection** button checks the local runtime and may send a short `OK` prompt to the selected local model; it contains no conversation or case data.

Before a live demonstration, run `\.venv\Scripts\python.exe .\scripts\check_local_assistant.py`. It checks model connectivity with one synthetic `OK` generation and confirms the local speech components are ready; it does not send conversation or evidence content.

### Local voice assistant

Voice chat combines local Whisper transcription, the selected local Ollama text model, and local Windows speech synthesis. It is a turn-based voice assistant, not real-time speech-to-speech. To install the voice-input files, run this once from the project root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup_voice_windows.ps1
```

The installer downloads the official `whisper.cpp` Windows x64 CPU bundle and multilingual `ggml-base.bin` model (about 157 MB combined), verifies both pinned SHA-256 hashes, and installs them under `models\whisper`. The bundle is pinned to upstream nightly build `b5907`; the model is pinned to the `ggerganov/whisper.cpp` revision recorded in the script. Both upstream projects publish MIT licenses. The model and executable are ignored by Git and are not fetched automatically by the application. Use `-Force` only when you intentionally want to replace existing voice files. If you store them elsewhere, set `DEEPGUARD_WHISPER_CPP_EXE` and `DEEPGUARD_WHISPER_MODEL_PATH` in the private `.env` file.

If transcription status remains unavailable after installation, run `models\whisper\whisper-cli.exe --version`, check that `models\whisper\ggml-base.bin` exists, and restart `run_windows.bat`. If speech output reports unavailable, install a Windows speech voice in **Settings → Time & language → Speech**, then restart the app and check voice status again.

The browser captures a short 16 kHz mono WAV only after **Voice input** is pressed. It posts the recording to the authenticated DeepGuard backend for local transcription, stops the microphone, and puts the transcript in the composer for review before sending. Temporary audio is deleted after transcription. On a local deployment, audio is processed on that computer; on a remote deployment, the configured backend host performs the transcription. Local speech output uses the installed Windows `System.Speech` voice; it does not require a voice model or cloud TTS. **Speak replies** enables automatic playback. **Continuous voice** explicitly enables the next listening turn after playback; each transcript remains editable before it is sent. Use **Stop voice** to release the microphone and stop playback.

If the voice status reports a missing executable or model, confirm the files exist at the configured paths and restart the backend. If the local Windows voice is unavailable, text responses continue to work. The voice loop is transcription → local text model → local TTS; it is not native realtime speech-to-speech and latency depends on the CPU/GPU.

After editing `.env`, stop the currently running `run_windows.bat` process with **Ctrl+C** in the terminal that launched it, then restart from the project root:

```powershell
.\run_windows.bat
```

This launcher uses `.venv\Scripts\python.exe`. If another API process already owns port 8000, stop the DeepGuard process from its own terminal before starting this launcher; the API must load the current code and apply migrations through `0007_assistant_memories` at startup.

Sign in, open the chat workspace and select **Test AI connection**. A successful check confirms the local Ollama runtime and model are reachable. Open **Memories** to add, correct, or forget user-approved notes. Notes are retrieved only for matching personal chats and never enter a case-linked chat. See [API configuration and chat routes](API_DOCUMENTATION.md#conversational-forensic-assistant) for local voice, memory, and request limits.

The local URLs are `http://127.0.0.1:5500/` for the frontend, `http://127.0.0.1:8000/docs` for the interactive API schema, and `http://127.0.0.1:8000/openapi.json` for the generated OpenAPI document.

On first API startup, Alembic applies the baseline migration and records schema version in `database/deepguard.db`. Existing tables and rows are preserved. If `DEEPGUARD_SECRET_KEY` is absent, a persistent local key is created at `database/.jwt_secret`. Keep both files private and backed up only under your data policy. Changing the secret invalidates tokens signed by the previous key.

The default CORS allowlist covers the frontend on ports 5173 and 5500 at `127.0.0.1` and `localhost`. Set `DEEPGUARD_CORS_ORIGINS` to a comma-separated list of the exact frontend origins when you use another port/hostname. For example: `http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:5500,http://localhost:5500`.

## First use

1. Create an examiner account or sign in.
2. Create an investigation case.
3. Choose a modality and upload/submit evidence with the active case selected.
4. Review the source analysis report, normalized evidence record, hash and custody event.
5. Run case fusion to inspect categorical correlations and contradictions.
6. Generate a case report. Leave interpretation blank to preserve the conservative `INCONCLUSIVE` assessment.
7. Export HTML, JSON and PDF and compare report ID, assessment and generated timestamp.

## Frontend browser checks

In `frontend/`, run `npm ci`, then `npx playwright install chromium`, then
`npm run test:e2e`. These Playwright checks mock the API and cover sign-in,
streamed chat responses with safe Markdown rendering, case creation, report
generation, and summary PDF export; they do not test a live backend deployment.

## Windows launch helper

`run_windows.bat` is included for convenience. Review it before use and confirm the API and frontend ports are available.
