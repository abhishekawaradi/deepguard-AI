# Final-Year Project Report Material

> Replace bracketed institutional fields and add the institution's required citation style, advisor details and approved dataset references before submission. Do not describe the prototype as an accredited forensic tool.

## Proposed title

**DeepGuard AI: An Explainable Multimodal Digital Evidence Analysis and Case Management Prototype**

**Student:** [Student name]  
**Programme / department:** [Programme, department]  
**Institution:** [Institution]  
**Supervisor:** [Supervisor]  
**Academic year:** [Year]

## Abstract

The rapid spread of synthetic media, phishing messages and repackaged mobile applications creates a need for tools that organize evidence and help analysts examine multiple digital modalities. DeepGuard AI is a case-based web prototype that combines image, video, audio, URL, APK, OCR/text and provenance analysis paths with authenticated case management. It also provides a local-first conversational forensic assistant with optional local Whisper transcription and Windows speech synthesis; voice turns remain reviewable before the transcript is sent to the configured chat model. The system preserves uploaded originals separately from analysis working copies, records SHA-256 digests, maintains hash-linked custody events, normalizes selected outputs, correlates compatible observations across modalities, and generates JSON, PDF and HTML case reports. The interface presents findings, raw model outputs, integrity context, uncertainty and limitations for analyst review. The project uses a ResNet18 image classifier and an MFCC/spectral-feature audio Random Forest as experimental components, alongside heuristic and static-analysis modules. The repository's saved image evaluation contains 30 test samples and reports 56.7% accuracy, 40.0% fake recall and ROC-AUC 0.453. The audio artifact reports 85.0% accuracy on 20 selected test samples. These small results are uncalibrated and do not establish external validity. The system is therefore an academic forensic decision-support prototype rather than an autonomous detector or legal conclusion engine.

## 1. Introduction and problem statement

Digital evidence may be an image, video, audio clip, URL, Android package, screenshot or file with provenance metadata. Existing single-task classifiers often provide only a label or score and do not preserve case context, source hashes, uncertainty or an audit history. DeepGuard AI explores a unified analyst workflow that keeps evidence identity and method context visible while reporting prototype model outputs separately from forensic interpretation.

**Problem statement:** Design and implement a web-based prototype that accepts multiple digital evidence types, preserves uploaded originals, runs modality-specific analyses, records traceable observations and produces an explainable case report without treating unvalidated model scores as forensic truth.

## 2. Aim and objectives

**Aim:** Build a case-centered multimodal evidence-analysis prototype with traceable acquisition, transparent limitations and analyst-controlled assessment.

1. Provide analyst registration, login and owner/admin/team-scoped investigations.
2. Accept evidence across seven modalities and preserve its identity with SHA-256.
3. Implement image/video/audio model or measurement pipelines and rule/static analysis for URL/APK/text/provenance.
4. Normalize available outputs into a common result structure with findings, evidence quality, uncertainty, integrity and reproducibility fields.
5. Correlate compatible observations without averaging unrelated uncalibrated scores.
6. Maintain a hash-linked custody history and protected artifact/report access.
7. Generate consistent JSON, searchable PDF and HTML reports from a case snapshot.
8. Evaluate selected prototype models honestly and document remaining scientific/security gates.
9. Provide a local conversational assistant with reviewed voice input and local speech output.

## 3. Scope

### Included

- Static browser client and FastAPI/SQLAlchemy backend.
- SQLite local demo persistence.
- Image, video, audio, URL, APK, OCR/text and provenance routes.
- Owner/admin/team-scoped case/evidence/report access, SHA-256 preservation checks and custody events.
- Common per-evidence normalization, categorical fusion, report generation and detailed readiness checks.
- Owner-scoped local-first chat with authenticated provider diagnostics and optional turn-based local voice.

### Excluded or not established

- Certified forensic conclusions, court admissibility or expert validation.
- Broad generalization, calibrated probabilities or production-grade deepfake detection.
- Dynamic website crawling, threat-intelligence lookup, APK execution/detonation, cloud-scale processing and public user administration.
- Durable analysis jobs, per-job parser sandboxing, production compliance controls and independently validated model performance.

## 4. System design

The browser sends bearer-authenticated requests to FastAPI. SQLAlchemy owns users, cases, analyses, evidence metadata, audit logs, token revocations, custody events and reports. Modality adapters preserve the original before calling `ai_engine/` logic. The service stores both the modality response and a normalized record; fusion reads stored results and correlates categorical findings. Report generation builds a versioned snapshot once, then emits JSON and PDF; the HTML view renders from the verified JSON snapshot.

See [System Architecture](SYSTEM_ARCHITECTURE.md), [Database Design](DATABASE_DESIGN.md), and [API Documentation](API_DOCUMENTATION.md).

## 5. Methodology

1. **Acquisition:** record case/uploader/time/name/MIME/size, calculate SHA-256 and store the immutable original plus a working copy.
2. **Analysis:** invoke modality-specific measurements, ML inference or heuristics; preserve the source output and generated artifacts.
3. **Normalization:** preserve observations and separate supporting, contradicting, non-diagnostic and unknown indicators. Include method/model/version availability, calibrated probability only if justified, otherwise `null`.
4. **Quality and uncertainty:** report `UNASSESSED` or `NOT_QUANTIFIED` where no validated procedure exists.
5. **Fusion:** correlate equivalent categorical evidence and expose conflicts; do not average scores across unrelated models.
6. **Assessment and reporting:** automated case conclusion defaults to `INCONCLUSIVE`; a report may carry an analyst assessment only with a written interpretation.

See [Forensic Methodology](FORENSIC_METHODOLOGY.md).

## 6. AI/ML components

The image model is a ResNet18 transfer-learning prototype with 224×224 inputs. The audio prototype is a Random Forest over MFCC and spectral features. Video reuses sampled-frame image analysis and temporal processing. URL, APK, OCR/text and provenance outputs primarily rely on heuristics, extraction or static indicators. The conversational assistant uses authorized retrieval tools and prompt-level source/uncertainty instructions; the server lists evidence IDs returned by case lookups. This is not model-weight training or a guarantee against hallucinations. Explainability artifacts are displayed as aids and are not interpreted as proof. Full model card fields and validation limits are in [Model Documentation](MODEL_DOCUMENTATION.md).

## 7. Evaluation and results

### Engineering verification

The latest recorded engineering check on 2026-12-09 passed 96 backend tests and 10 Playwright browser scenarios. Coverage includes authentication, team access, evidence preservation, hash-linked custody, normalized output, selected modality API paths, categorical fusion, error redaction, report exports, migrations, dataset leakage detection and training refusal, calibration sample/source-group floors, uncalibrated score handling, local assistant diagnostics and voice APIs. A separate local model generation and Windows TTS→Whisper round trip passed; Playwright mocks the microphone and API. Modality route tests stub expensive inference code; these checks verify engineering behavior, not model accuracy. See [Testing](TESTING.md).

### Saved image metrics

The repository records a test set of 30 images: accuracy 0.566667; fake-class precision 0.600; fake-class recall 0.400; fake-class F1 0.480; ROC-AUC 0.453333; confusion matrix `[[11,4],[9,6]]` (REAL/FAKE). This is weak performance and too small for a reliable operational claim.

### Saved audio metrics

The repository records 20 test samples from a selected ASVspoof 2021 DF sample set: accuracy 0.85; confusion matrix `[[9,1],[2,8]]` (REAL/FAKE). Source selection and identity/attack-level partitioning have not been independently audited. The metric is a project prototype result, not external validation.

### Conclusions from evaluation

The saved results support continued research, not deployment. Neither model is calibrated. Other modalities have no benchmark metric artifacts in the project. Avoid comparing the image and audio scores as if they measured the same task.

## 8. Security, privacy and ethics

Implemented controls include Argon2 password hashes, short-lived JWTs with server-side logout revocation, owner/admin/team checks, private original storage, protected visualization routes, restricted CORS defaults, hash-checked exports, streamed upload limits, per-route throttles and analysis concurrency caps. Remaining deployment work includes durable jobs and progress, per-job parser isolation, secure transport, managed secrets, data retention controls and an independent review. Use only evidence that the examiner is authorized to process.

## 9. Limitations

- Small and incompletely documented model datasets; weak image test metrics; no independent external validation.
- No calibration; model outputs must not be called forensic probabilities.
- Evidence quality and uncertainty are explicitly unscored/unquantified.
- Modality route tests substitute/stub costly models.
- Voice is a sequential transcription → text generation → speech workflow, not real-time speech-to-speech; real microphone use still depends on browser permission and the local runtime.
- The assistant has no rights-cleared, examiner-reviewed grounding benchmark or fine-tuning corpus. Retrieved-record IDs improve traceability but do not prove that each generated statement is supported by the cited record.
- Video frame sampling is partial coverage; OCR and parser behavior depends on optional system tools.
- URL analysis does not fetch pages or query current reputation sources.
- APK analysis is static; no dynamic behavior is observed.
- Local SQLite, one-instance operation, in-process rate limits, synchronous analysis requests and missing per-job parser isolation are demo constraints.
- Hash chains need independently stored checkpoints to resist terminal event/database deletion.

## 10. Future work

Obtain authoritative dataset citations/license/consent records; build source-identity-disjoint datasets and independent benchmarks; improve image false-negative performance; collect a larger representative audio corpus; add calibration only after sufficient validation; test video/URL/APK/OCR/provenance with labeled sets; establish durable jobs and per-job parser sandboxing; validate browser accessibility and export rendering; and conduct examiner usability studies.

## 11. Conclusion

DeepGuard AI demonstrates how multimodal analysis can be organized around a case record, preserved evidence identity, normalized observations, auditability and restrained reporting. Its main engineering contribution is the end-to-end analyst workflow; its main research limitation is the lack of representative external model validation. The result is suitable as an academic prototype and demonstration, not as standalone forensic proof.

## Suggested references to complete

Add primary citations for the original ResNet paper, the source FaceForensics++ dataset and license, the ASVspoof 2021 DF dataset and protocol, Grad-CAM, relevant digital-evidence standards, FastAPI, SQLAlchemy, PyTorch and the precise OCR/APK libraries and versions actually used. Verify citation details and institutional formatting before submission.
