# DeepGuard AI Browser Extension (Manifest V3)

Load unpacked in Chrome or Microsoft Edge for live competition demos:

1. Start the DeepGuard API (`.\run_windows.bat`).
2. Open `chrome://extensions` (or `edge://extensions`) and enable **Developer mode**.
3. Click **Load unpacked** and select this `browser_extension/` folder.
4. Click the DeepGuard extension icon, sign in with your examiner account, and click **Triage Current Tab** — or right-click any suspicious link or text on a webpage and choose **Triage Link with DeepGuard AI**.
5. For call screening, set the workspace URL if needed and choose **Open LiveShield**. Sign in to DeepGuard, acknowledge consent, then start analysis. The app uses the browser's native sharing chooser; the extension is a launcher and does not obtain call media itself. Audio availability depends on the browser, operating system, and selected tab.

LiveShield works with a user-selected tab/window/screen only when the browser exposes the shared media. It does not inspect encrypted platform internals, protected media, or arbitrary calls automatically. See `docs/LIVESHIELD_BROWSER_SUPPORT.md` and `docs/LIVESHIELD_LIMITATIONS.md`.
