# LiveShield testing

## Automated checks

The LiveShield API tests cover session consent validation, active-session conflict, stop/report/event-chain verification, owner isolation, append-only examiner review, and authenticated audio/video WebSocket integration with mocked detector outputs. The video detector test covers a missing cascade asset and its explicit unavailable status. WebSocket tests verify persistence and live return of server outputs, browser-reported frame metadata, and one server-generated event after repeated high mock outputs. Migration tests verify the new `0010_liveshield_sessions` schema. A Playwright scenario checks the extension deep link and verifies that canceling the browser chooser creates no server session; the scenario still needs a browser run.

Run from the project root in the Windows virtual environment. For live video demos only, install the OpenCV cascade once with `powershell -ExecutionPolicy Bypass -File .\scripts\setup_liveshield_face_cascade.ps1`; that setup downloads an official asset and is not required for tests.

```powershell
.\.venv\Scripts\python.exe -m unittest backend.tests.test_liveshield_api backend.tests.test_database_migrations
node --check frontend\app.js
node --check frontend\modules\liveshield.js
node --check browser_extension\popup.js
```

Run the complete backend suite using the command in [TESTING.md](TESTING.md). These tests stub model inference in API/WebSocket integration tests; they check wiring, not model accuracy.

## Manual browser checks still required

On each target browser/OS, test permission granted, permission denied, picker canceled, tab audio present/absent, camera/microphone choice, device removal, stream ended, backend unavailable, token revoked, case-linked access, stop/release, and report export. Check mobile layout and keyboard/screen-reader behavior. Verify the call itself continues unaffected if using an application-provided MediaStream integration hook.

## Model and performance checks

Use consented and rights-cleared datasets; follow the source/speaker-grouped protocol in [MODEL_EVALUATION](LIVESHIELD_MODEL_EVALUATION.md). The displayed server model latency excludes browser capture, network transfer, queueing, and rendering. Do not turn existing unit fixtures into claimed operational accuracy.

Playwright coverage may require installing the pinned Chromium executable. If browser binaries are unavailable, report that the test bodies did not run. No live camera, microphone, call platform, or benchmark dataset was available for automated tests in this implementation.
