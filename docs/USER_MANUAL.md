# Examiner User Manual

## Sign in and cases

1. Open the frontend URL from [Installation](INSTALLATION.md).
2. Create an analyst account or sign in. Account registration is open in the local prototype; do not expose it publicly without an access policy.
3. In **Investigation desk**, create a case with a descriptive title and priority.
4. Select a case and open **Forensic analysis**. Choose a modality, select a compatible file or enter a URL, and run analysis. Supported file size/format feedback is shown in the UI; server-side limits should be checked for each upload route.

## Read results carefully

Each analysis includes the source engine response and, for new evidence records, a normalized forensic result. Review these sections:

- **Evidence identity:** evidence ID, case, original filename, acquisition time and SHA-256.
- **Integrity:** compare submitted, preserved-original and working-copy hashes. `VERIFIED` means the current bytes match the recorded SHA-256. `INTEGRITY_UNVERIFIED` means the equality could not be established.
- **Model output:** raw score and class, model/version when available, calibration status. A raw output is not a forensic probability.
- **Findings:** distinguish the underlying observation from its interpretation. Check `SUPPORTING`, `CONTRADICTING`, `NON_DIAGNOSTIC`, and `UNKNOWN` groups and read each limitation.
- **Quality and uncertainty:** the prototype can report `UNASSESSED` and `NOT_QUANTIFIED`. These are explicit gaps, not favorable confidence levels.
- **Visual artifacts:** heatmaps are exploratory explanations, not proof that a highlighted region caused the model decision.

## Custody and originals

In **Reports & fusion**, inspect the case evidence register and chain of custody. The verification endpoint recomputes the returned chain snapshot. Download an original only through the protected evidence action; the API checks the stored SHA-256 and records an access event. Keep a separate trusted checkpoint if stronger deletion detection is required.

## Fusion

Run **Case fusion** after adding multiple modalities. Fusion preserves each modality's score and correlates compatible findings; it does not average unlike scores. Review modality coverage and contradictions. No statistically validated overall probability is available.

## Export a report

1. Generate a forensic report snapshot for the active case.
2. Choose a controlled assessment and provide the written analyst basis. If the interpretation is empty, the report remains `INCONCLUSIVE`.
3. Download HTML, JSON and PDF. Exports are owner-authorized; JSON and PDF hashes are verified before transfer, and each export is recorded in custody. HTML includes a hash header and is rendered from the verified JSON snapshot.
4. Compare report ID, case ID, generated time, assessment and analysis/evidence counts across exports.

## Conversational assistant

After sign-in, the Assistant workspace opens by default. Select a case before starting a new chat when you want the assistant to search saved case evidence. Existing conversations retain their original case link. A general conversation can explain forensic concepts and reason about text you enter, but it cannot read a case you did not link.

The assistant can retrieve the linked case's evidence inventory and stored analysis findings. It does not run a fresh analysis or change case data. For a new file, choose the matching image, video, audio, APK, OCR/text, or provenance mode and attach it; DeepGuard processes it with the existing analyzer and associates the resulting evidence with the selected case. PDF files are not a supported chat attachment. The default text model is local Ollama; raw forensic files are not sent to it.

Press **Voice input** to request microphone access. The local Whisper executable transcribes a short recording and stops the microphone. Review or edit the transcript in the composer before you send it. **Speak replies** reads responses with the installed local Windows voice. Turn on **Continuous voice** to start another recording after speech playback; transcripts still wait for your review. **Pause voice** pauses playback, and **Stop voice** ends recording and playback immediately. Install the local whisper.cpp executable and model using the steps in [Installation](INSTALLATION.md); Windows speech output also requires a working installed system voice. Without these components, text chat remains available. Follow the [submission runbook](SUBMISSION_RUNBOOK.md) for a complete demo walkthrough.

### Monitor a live browser call (experimental)

Select **Monitor shared call audio** during a call. In the browser's share dialog, select the call tab/window and enable its audio. Stop sharing or use **Stop call monitor** to end it. The browser sends only the shared audio to the configured authenticated DeepGuard backend (the default local setup runs it on this computer); it does not send call video, and the server does not retain the audio. The monitor analyzes four-second audio windows with the existing prototype speech classifier and updates every two seconds. Two consecutive high-score windows trigger a **possible synthetic-voice** warning. Results are uncalibrated: a warning can be wrong, and no warning does not establish that the caller is real. Verify payment, password, or urgent requests through a trusted callback or another channel. Browser support for shared audio varies, and this does not directly monitor ordinary phone calls.

Open **Memories** to save preferences, projects, tasks, or decisions explicitly. Correct or forget saved notes from the same panel. Matching approved notes may be used in personal conversations. Case-linked chats do not receive personal memories. Credential-like strings are rejected, but do not store passwords, API keys, tokens, or unnecessary sensitive information.

The provider status reports whether local Ollama and its configured model are reachable. Without the local runtime/model, the user message is saved and the assistant reports the specific error; it never returns a canned answer or switches to a hosted provider. Treat generated text as an investigative aid: check its evidence IDs and stored observations against the source reports, and do not treat it as a legal conclusion or calibrated probability.

## Sign out and errors

Sign out calls the API to revoke the current bearer token and clears local browser session data. If the API is unreachable, the browser still clears its local state and the UI says that server revocation could not be confirmed. For an API error, read the plain-language detail, confirm the backend is running, and review `/health/detailed`; do not treat a missing optional parser/model as a valid negative result.
