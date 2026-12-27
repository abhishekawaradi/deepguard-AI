# DeepGuard AI — Competition Readiness Plan

## Current position

DeepGuard is a functioning local-first academic prototype with case management, evidence hashing, custody events, multimodal analysis routes, reports, a local conversational assistant, local voice controls, and experimental browser-shared call screening. Its strongest competition story is the complete examiner workflow and careful separation of observations from conclusions.

It is not a validated deepfake/scam detector. The recorded image results are 30 samples, 56.7% accuracy, 40% fake recall, and 0.453 ROC-AUC on data with source overlap. The recorded audio result is 85% accuracy on 20 selected samples without an audited speaker-disjoint test. Those figures cannot support real-world detection claims. No model weights were trained in this project upgrade because the repository does not establish sufficient rights, source provenance, or an independent evaluation protocol for the bundled corpora.

The examiner finding-review API and append-only history, optional Ed25519 case-package signatures, encrypted local SQLite backup/restore utility, and live audio/video processing-time labels have now been implemented. The reviewer UI and browser workflows still need Playwright verification on a machine with the matching Chromium browser. The local assistant grounding evaluator has no examiner-reviewed records yet, so it reports null metrics.

## Priority 0 — establish scientific credibility

1. **Dataset cards and rights:** for every dataset, record its primary citation, license/consent, acquisition date, label definitions, source identity, exclusions, preprocessing, and content hashes. Have a reviewer verify the rights before the dataset is used.
2. **Leakage-resistant splits:** group images by original video/person/manipulation family and audio by speaker/source/attack family. Audit exact and near-duplicate media. Keep a sequestered test set unavailable during training and model selection.
3. **Baseline reproduction:** reproduce the current checkpoint results from a clean environment and compare them with simple baselines. Record the code revision, dependency lock, checkpoint digest, seed, hardware, and output artifacts.
4. **External evaluation:** test on sources and manipulation methods absent from training. Report class counts, confusion matrices, recall/precision by class, balanced accuracy, ROC/PR curves, false-alarm/miss rates, and uncertainty intervals appropriate for clustered sources.
5. **Operating threshold:** choose thresholds on validation data using a predeclared cost of false alerts vs missed manipulations. Freeze thresholds before the final test. Keep calibration separate and report the score as uncalibrated until the independent evaluation passes.
6. **Model error review:** inspect false positives and false negatives by source, codec, lighting, language, device, and manipulation method. Improve the model only using training/validation data, then rerun the untouched test once.

**Acceptance gate:** no claim of reliable detection until independent, rights-reviewed test evidence supports it. Passing the software's minimum sample counts alone is not scientific validation.

## Priority 1 — make the examiner demo memorable and honest

- Use the synthetic scam triage route as a guided demo. It generates synthetic image/text/URL input and runs the actual current pipeline; show returned statuses and findings, and keep this fixture out of scientific metrics. Audio/video/APK demo fixtures and a verified screenshot set still need preparation.
- Add a comparison screen that shows the original hash, analysis method/version, evidence quality, raw score/calibration state, findings, conflicting observations, and an examiner's written interpretation.
- Add a source-linked answer panel for the assistant: each case-specific statement cites an actual evidence ID, with separate observation, interpretation, and limitation sections. Measure citation and unsupported-claim errors on a reviewed question set.
- Add a model/evaluation dashboard showing dataset/split identifiers, class counts, leakage checks, threshold, confusion matrix, ROC/PR curves, and calibration status. Clearly label prototype results.
- Exercise the implemented examiner review workflow end to end: accept, reject, or correct findings with rationale; verify the source finding remains unchanged and that reports/export preserve review history.
- Rehearse live-call screening with explicit browser share consent, stop control, server processing-time display, and the persistent “Experimental – Not independently validated” label. It remains an experimental cue until representative validation is done.
- Capture genuine screenshots from a successful run of this build, add a short architecture diagram and limitations slide, and keep the actual demo outputs unedited. No screenshots were captured as part of this implementation pass.

## Priority 2 — improve model and modality coverage

| Modality | Upgrade | Evidence needed before stronger claims |
| --- | --- | --- |
| Image | Compare the current ResNet with modern detectors and simple frequency/texture baselines; inspect robustness to compression, crop, resize, and unseen generators | Rights-reviewed source-disjoint external test; false-negative analysis; calibration only after performance evaluation |
| Audio | Evaluate a current speech anti-spoof model alongside the existing MFCC Random Forest; test codec, noise, language, speaker, and unseen TTS/voice-conversion families | Speaker- and attack-disjoint results; short-window live-call tests; threshold/latency analysis |
| Video/live calls | Add synchronized audio/video windows, frame coverage and quality reporting, temporal consistency and lip-sync observations | Consented real/synthetic calls across supported browsers and network conditions; false alerts, misses, and latency |
| URL | Add an optional, isolated reputation lookup with strict SSRF protections, bounded redirects, private-address blocking, timeouts, and source timestamps | Labeled benign/phishing dataset; safe-fetch security tests; reputation freshness and false-positive analysis |
| APK | Keep static analysis; add an isolated dynamic sandbox only if resource and network containment are available | Malformed package/resource tests, reproducible app behavior, benign/malicious corpus and sandbox threat review |
| Text/OCR | Report OCR confidence/quality and supported languages; separate extracted text from rule hits and analyst interpretation | Multilingual and image-quality benchmark with human-reviewed labels |
| Provenance | Install and pin a supported C2PA validator; test valid, invalid, expired, missing and tampered manifests across formats | Real fixtures with expected validation codes; document what signature validation does and does not establish |
| Fusion | Preserve categorical correlation until joint labeled data exists; then compare a predeclared fusion model against each modality baseline | Case-level source-disjoint dataset, external evaluation, ablations, calibration and subgroup analysis |

Do not add one large joint model until data volume, source identity, rights, and joint ground truth exist. More modalities do not automatically improve evidence quality.

## Priority 3 — make the assistant more dependable

The assistant currently uses a local language model, authorized read-only evidence/project lookup tools, and system instructions. These are retrieval and prompt guardrails, not model-weight training and not a guarantee against hallucination.

1. Build a rights-cleared evaluation set of examiner questions with expected evidence references and acceptable abstentions.
2. Score factual correctness, evidence-ID citation correctness, unsupported claims, privacy leakage, prompt-injection resistance, and refusal/abstention quality.
3. Add reviewer-approved examples and retrieval from versioned project guidance. Keep uploaded evidence and OCR text marked as untrusted data.
4. Require a lookup for case-specific questions, show the evidence IDs used, and report when no record was found.
5. Fine-tune only if there is a rights-cleared labeled corpus and held-out evaluation proving that it improves those measures over the prompt-plus-retrieval baseline.

## Priority 4 — harden for realistic use

- Move media parsing and model inference to durable background workers with job IDs, progress, cancellation, retries, and per-job CPU/memory/time/archive limits.
- Replace in-process rate limits with a shared store before multiple API workers; use a supported server database and rehearse migration and restore.
- Add MFA, account recovery, organization policy, secret rotation, production TLS/security headers, audit monitoring, encrypted backups, and documented retention/deletion.
- Keep Ed25519 private keys in managed restricted storage, distribute trusted public keys separately, preserve periodic custody checkpoints outside the primary database, and rehearse encrypted backup restoration.
- Add keyboard/screen-reader checks, supported-browser/mobile checks, real-backend browser tests, deployment-image tests, load tests, and parser fuzzing.
- Complete the project license only after the rights holder selects redistribution terms. Reconcile roadmap documents and remove or document unused legacy modules.

## Suggested project sequence

1. **Before the next presentation:** guided synthetic demo, clearer status/citation UI, verified screenshots, concise architecture and honest results.
2. **Before claiming model improvement:** dataset rights review, source-disjoint split and reproducible baseline.
3. **Before claiming detection performance:** untouched external modality-specific evaluation, operating thresholds, error analysis and uncertainty.
4. **Before public or case-sensitive deployment:** isolated workers, production identity/security controls, verified storage/backup, independent security and examiner review.

The current status and implementation gates are recorded in [Completion Matrix](COMPLETION_MATRIX.md), [Final Project Status](FINAL_PROJECT_STATUS.md), [Dataset Provenance](DATASET_PROVENANCE.md), [Calibration](CALIBRATION.md), [Security Checklist](SECURITY_CHECKLIST.md), [Production Deployment](PRODUCTION_DEPLOYMENT.md), and [Testing](TESTING.md).
