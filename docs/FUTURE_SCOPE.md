# Future Scope and Research Roadmap

## Priority 1 — dataset validity

- Publish source citations, license/consent, class definitions, hashing manifest and cleaning policy for every benchmark.
- Split by subject/source and manipulation family; audit duplicates and leakage.
- Keep a sequestered external test set covering generators, codecs, resolutions, speakers, accents, environments and post-processing.
- Add confidence intervals only after an appropriate sampling design and statistical method are justified.

## Priority 2 — model validity and calibration

- Improve image false-negative behavior and establish a fixed, pre-registered operating threshold.
- Expand independent audio spoof tests across speakers, codecs and unseen attack families.
- Evaluate sampled-frame video separately from image classification and quantify temporal coverage.
- Develop OCR, URL, APK and provenance labeled evaluation sets with representative benign and suspicious examples.
- Calibrate outputs on a separate, representative calibration set; report calibration error and threshold trade-offs. Keep `CALIBRATION_NOT_AVAILABLE` until completed.
- Test explanation faithfulness, not only generate Grad-CAM images.

## Priority 3 — security and operations

- Replace in-process throttles with a shared limiter before running multiple API workers; keep the existing streamed size ceilings and add per-route timeout/resource acceptance checks.
- Isolate media decoders, archive readers, OCR and APK parsing in resource-limited worker containers.
- Extend the existing SQLite migrations and case-sharing policy to a supported server database; add backup/restore drills, retention controls and administrator lifecycle policy.
- Anchor signed custody checkpoints in independent storage.
- Add real-backend browser end-to-end and deployment-image integration checks, plus resource/performance profiles.
- Add MFA, account recovery, secret rotation, production TLS/security headers and incident monitoring.

## Priority 4 — forensic and analyst validation

- Have qualified examiners review finding language, contradictory evidence handling and the report layout.
- Conduct usability studies to measure whether analysts distinguish raw score, observation, interpretation and assessment.
- Document operational procedures, evidence authority, privacy and legal context for the jurisdiction in which it may be used.

Any future feature should preserve source evidence, disclose uncertainty and avoid presenting prototype scores as forensic certainty.

## Competition readiness — implementation gates

1. **Research integrity:** complete dataset cards with authoritative citations, exact rights, labels, collection and cleaning methods, hashes, subject/source identities, split membership, and known leakage checks. Do not train or publish performance claims from data whose rights or provenance are unknown.
2. **Reproducible evaluation:** freeze the model/checkpoint and threshold before a source-disjoint external test; record environment, dependencies, random seeds, per-class confusion matrices, precision/recall, ROC/PR curves, uncertainty intervals that account for source clustering, and error examples. Keep calibration data separate from training and testing.
3. **Live-call assessment:** collect consented browser-call clips with real and synthetic speech/video, multiple codecs, speakers, languages, noise and lighting. Measure latency, coverage, false-alert rate and miss rate. Do not claim phone-call support or caller authentication without a tested integration and evidence.
4. **Examiner validation:** ask independent examiners to review the report, evidence labels, contradictions, uncertainty language and workflow. Document changes from their feedback and preserve a demo script with a known expected outcome.
5. **Operational readiness:** exercise a clean install, database upgrade, backup restoration, access-control matrix, large/malformed media, resource limits and report-package verification. Obtain the rights holder's choice of project license before redistribution.

### AI assistant grounding

The assistant uses a configured language model with authorized read-only project/evidence lookup tools and system instructions. This is retrieval and instruction grounding, not model-weight training, and it cannot guarantee truthful generation. To make its answers more dependable, compare answers against known evidence cases, measure unsupported-claim and citation error rates, add reviewer-approved examples, and require human review for all forensic interpretations. Fine-tuning should wait until there is a rights-cleared, carefully labeled conversation/evidence corpus and a held-out evaluation set.
