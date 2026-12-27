# DeepGuard AI — 25-Slide Presentation Script

Use this as slide-ready material and speaker notes. Add screenshots from the running local app and replace bracketed academic details. Do not imply unverified model performance.

## Slide 1 — Title

**DeepGuard AI: Explainable Multimodal Digital Evidence Analysis**

- Final-year CSE AIML project
- [Student] · [Guide] · [Institution] · [Academic year]
- Prototype for analyst decision support

**Speaker note:** The system organizes digital evidence and analysis in a case workflow; it is not an autonomous forensic authority.

## Slide 2 — Problem statement

- Synthetic media, phishing content and suspicious apps span different data types.
- Single-modality tools often separate scores from evidence identity and case context.
- Analysts need traceable, reviewable observations and explicit uncertainty.

## Slide 3 — Motivation

- Keep original evidence unchanged and verifiable.
- Help analysts view multiple modalities in one investigation.
- Explain what was measured and where model limits remain.

## Slide 4 — Existing-system gap

- Many demos return a binary fake/real label.
- Raw model confidence can be mistaken for a probability of truth.
- Evidence acquisition, custody and contradictory observations are often omitted.

## Slide 5 — Proposed system

- Authenticated examiner workspace and case register.
- Seven modality analysis paths.
- Evidence vault, hash checks, normalized records and custody events.
- Categorical fusion and controlled, analyst-reviewed reports.
- Local-first conversational forensic assistant with review-before-send voice input and local speech output.

## Slide 6 — Objectives

- Preserve and trace evidence.
- Connect modality analysis to owned cases.
- Normalize observations while retaining source reports.
- Correlate signals without averaging unrelated scores.
- Generate consistent JSON, PDF and HTML exports.
- Explain project evidence conversationally and support turn-based local voice interaction.

## Slide 7 — Architecture

```text
Browser UI → FastAPI → case/auth controls → evidence intake → modality engine
                                                   ↓
                                   normalized results + custody
                                                   ↓
                                   SQLite + private evidence vault
                                                   ↓
                             fusion + JSON/PDF/HTML case snapshot
```

**Speaker note:** Frontend, API, analysis modules, storage and reporting are separate layers.

## Slide 8 — Technologies

- Frontend: HTML, CSS, vanilla JavaScript.
- Backend: Python, FastAPI, Pydantic, SQLAlchemy.
- Data: SQLite and private filesystem vault.
- AI/analysis: PyTorch/torchvision, scikit-learn, OpenCV, librosa, OCR and APK parser libraries.
- Security: Argon2 password hashing, JWT, token revocation and owner checks.
- Assistant: local Ollama text generation, local whisper.cpp transcription and Windows `System.Speech` output.

## Slide 9 — Data and model scope

- Image: saved prototype training history records 140 train / 30 validation / 30 test images.
- Audio: saved metrics record 200 selected ASVspoof 2021 DF examples; 160 / 20 / 20 split.
- Other modalities have no project benchmark metrics recorded.
- Dataset manifests and independent source/identity split audits are incomplete.

## Slide 10 — Evidence acquisition

- Create case and associate evidence.
- Save original bytes separately from analysis working copy.
- Record evidence ID, uploader, timestamp, file label, size and SHA-256.
- Verify the working-copy hash before analysis.

## Slide 11 — Image analysis

- Pixel/compression observations, face features and ResNet18 output.
- 224×224 classifier input; Grad-CAM/visual artifacts where available.
- Recorded 30-image test: 56.7% accuracy, 40.0% fake recall, ROC-AUC 0.453.
- This result is weak and not externally validated or calibrated.

## Slide 12 — Video analysis

- Video decoding and representative frame sampling.
- Frame-level analysis plus temporal aggregation/observations.
- Coverage depends on FPS, codec, duration, resolution and decoding.
- No independent labeled video benchmark result is recorded.

## Slide 13 — Audio analysis

- Waveform, spectrogram, MFCC and spectral features.
- Random Forest prototype over 90 features.
- Recorded 20-example test: 85% accuracy; confusion matrix `[[9,1],[2,8]]` in REAL/FAKE order.
- Small selected test; no calibrated forensic probability.

## Slide 14 — URL scam analysis

- URL structure and lexical indicators.
- Output explains indicator categories and risk score.
- The route hashes the submitted URL text and does not fetch the site.
- Heuristic indicators do not prove maliciousness.

## Slide 15 — APK static analysis

- Static package/manifest/permission/string and parser-derived indicators.
- No APK execution or sandbox detonation.
- Dangerous permissions alone do not establish malware.
- No labeled APK benchmark is recorded.

## Slide 16 — OCR and text

- Screenshot OCR plus scam/social-engineering indicator analysis.
- OCR can omit or substitute characters; quality depends on image/language/tooling.
- Extracted terms need context and analyst review.
- No labeled OCR/scam evaluation is recorded.

## Slide 17 — Provenance

- SHA-256, metadata and provenance indicators.
- Missing metadata may follow normal sharing or export.
- Metadata alone cannot prove editing or original source.
- Findings use controlled, inconclusive terminology.

## Slide 18 — Explainable AI

- Preserve model name/version/output when available.
- Display Grad-CAM/visualization artifacts as attention aids.
- Separate observation from interpretation.
- Saliency is not a causal explanation or proof.

## Slide 19 — Normalized result and quality

- Common evidence ID, case, modality, time, hash/integrity and method fields.
- Findings grouped as support, contradiction, non-diagnostic or unknown.
- Quality is `UNASSESSED`; uncertainty is `NOT_QUANTIFIED` without validated scoring.
- Calibrated probability remains `null` unless defensibly available.

## Slide 20 — Multimodal fusion

- Correlate matching categorical observations.
- Preserve original modality outputs and contradictions.
- Do not average unrelated model probabilities.
- No validated statistical fusion score is currently produced.

## Slide 21 — Report generation

- Snapshot includes case, evidence, integrity, custody, analyses, findings, fusion, uncertainty and limitations.
- JSON and PDF derive from one report object.
- HTML is rendered from the verified JSON snapshot.
- Blank analyst interpretation leaves the assessment `INCONCLUSIVE`.

## Slide 22 — Security and privacy

- Argon2 password hashes; short-lived JWT with server-side logout revocation.
- Owner/admin/team-scoped cases, evidence and report exports.
- Originals stored privately; generated analysis artifacts require authentication.
- Upload size limits, in-process rate limits and concurrency caps are implemented; durable job progress, per-job sandboxing and production hardening remain future work.

## Slide 23 — Testing and results

- Backend unit/API tests cover selected auth, authorization, custody, normalization, fusion and report paths.
- Upload integration tests stub expensive model calls; they test plumbing only.
- Image and audio metrics shown on slides 11 and 13 are the only recorded prototype metrics.
- Latest recorded local checks (2026-12-09): 96 backend tests and 10 Playwright browser scenarios passed. Local Ollama generation and a Windows TTS→Whisper round trip also passed; Playwright simulates the microphone, so demonstrate real microphone capture live.

## Slide 24 — Limitations and future scope

- Small, incompletely audited datasets; no external validation or calibration.
- Quality and uncertainty are not quantitatively assessed.
- Add representative identity-disjoint datasets and independent benchmarks.
- Add durable jobs/progress, isolated workers with per-job limits, a shared production limiter and account recovery/MFA.
- Obtain and record authoritative dataset rights/provenance, then run adequately powered source/speaker-disjoint evaluations and calibration.

## Slide 25 — Conclusion

- Demonstrates a case-centered multimodal evidence workflow.
- Makes hashes, custody, observations, model outputs and limits visible.
- Prototype is a research/academic decision-support system, not conclusive proof.
- **Demo:** sign in → create case → analyze evidence → inspect hashes/findings → fusion → chain → export report → ask the assistant a question → review a voice transcript → play the local speech reply.
