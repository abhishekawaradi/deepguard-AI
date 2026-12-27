# DeepGuard AI frontend

The maintained UI is the static HTML/CSS/JavaScript app served by
`index.html`, `style.css`, and `app.js`. It talks to the FastAPI service and
does not require a React build step. `app.js` owns workspace state and page
rendering; `modules/api-client.js` owns API requests, authentication headers,
error mapping, and protected downloads. The unused, zero-byte React scaffold
was removed so there is one frontend entry point.

## Local run

From the project root, start both services with `run_windows.bat` on Windows or
`./run_linux.sh` on Linux/macOS. The UI is at `http://127.0.0.1:5500/` and the
API is at `http://127.0.0.1:8000/`.

For a standalone UI session, run `python -m http.server 5500 --bind 127.0.0.1`
from this directory after starting the API.

## Browser tests

Install Node.js 20 or newer, then run:

```powershell
npm ci
npx playwright install chromium
npm run test:e2e
```

The tests mock the API boundary and exercise sign-in errors, case creation,
report generation, and the review-PDF export link. They do not substitute for
the backend integration suite or a test against a live deployment.
