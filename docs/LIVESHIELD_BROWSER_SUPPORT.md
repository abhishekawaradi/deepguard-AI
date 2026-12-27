# LiveShield browser support

LiveShield depends on browser capture APIs and support varies by browser, operating system, and the selected surface. This project has not completed a cross-browser compatibility or device matrix, so the table describes intended paths, not a certification.

| Browser | Camera/microphone | Tab/window/screen sharing | Extension |
|---|---|---|---|
| Chrome desktop | `getUserMedia()` with browser permission; device selection is offered when devices are enumerable | `getDisplayMedia()` with the browser picker; system and tab audio availability vary | Manifest V3 launcher supported; it does not directly capture a tab |
| Edge desktop | Standard capture APIs are expected where supported by the installed version; verify locally | Browser picker and audio support vary | Chromium extension may load unpacked; not tested here |
| Firefox desktop | `getUserMedia()` is expected in supported secure contexts | `getDisplayMedia()` support and audio options vary; not tested here | The supplied extension is Chrome Manifest V3 and is not claimed compatible |
| Safari / mobile browsers | API, codec, and permission support vary substantially | Tab capture, audio sharing, background execution, and WebSocket behavior vary | Not supported by the supplied extension |

For non-local deployments, camera/microphone APIs generally require a secure context (HTTPS). Localhost is treated as a secure context by modern browsers. The application does not request media until the user clicks start. A denied permission or canceled browser picker starts no analysis session.

Third-party compatibility must be tested against the exact call service, browser, OS, and capture option. Cross-origin restrictions, encrypted media, protected content, browser policy, and platform terms can prevent capture. When the selected stream lacks audio, LiveShield reports that audio was not shared; it does not infer audio from call internals.

No automated compatibility matrix or real call-session test was run in this implementation pass. See [testing](LIVESHIELD_TESTING.md) and [limitations](LIVESHIELD_LIMITATIONS.md).
