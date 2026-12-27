# DeepGuard AI — Viva Questions and Answers

Answers are intentionally candid. If the examiner asks about unsupported validation, state the limitation and proposed experiment rather than inventing a result.

## Architecture and project design

1. **What problem does DeepGuard AI address?**  It organizes evidence from multiple digital modalities, runs existing analysis paths, and keeps outputs tied to cases, hashes and limitations for human review.
2. **Why use a case-centered design?**  An investigation needs evidence identity, acquisition context, related analyses, custody events and a report; a standalone classifier result loses that context.
3. **What are the major layers?**  Static browser UI, FastAPI routes, business/evidence/report services, modality engines, SQLAlchemy/SQLite, private evidence storage and audit/custody records.
4. **Why FastAPI?**  It provides typed request validation, asynchronous upload support, dependency injection and generated OpenAPI documentation in the Python ecosystem used by the project.
5. **Why keep modality engines separate?**  Each pipeline can be tested and changed independently, while the API adapter owns case checks, evidence lifecycle and persistence.
6. **What is the frontend stack?**  Static HTML, CSS and vanilla JavaScript served over HTTP; there is no frontend bundler/build requirement.
7. **What does SQLite provide here?**  Lightweight relational storage suitable for a single-instance academic demo; it is not the recommended multi-user production database.
8. **How does the demo workflow work?**  Authenticate, create a case, submit evidence, review hash and analysis, run fusion, inspect custody, then generate and export a report.

## Machine learning and evaluation

9. **Which image model is used?**  A ResNet18 transfer-learning prototype with a 224×224 input, trained with a classifier-head phase and last-block fine-tuning.
10. **What image augmentation is used?**  The training script includes random horizontal flip, small rotation and color jitter; exact transforms are defined in the training file.
11. **What are the image model's recorded results?**  On 30 recorded test examples: 56.7% accuracy, 60.0% fake precision, 40.0% fake recall, 48.0% fake F1 and 0.453 ROC-AUC.
12. **What does the image confusion matrix mean?**  In REAL/FAKE order it is `[[11,4],[9,6]]`: 11 real classified real, 4 real classified fake, 9 fake missed as real, and 6 fake classified fake.
13. **Is that image performance adequate?**  No. The result is weak, the sample is small, and there is no independent external validation; the model is experimental.
14. **What is the audio model?**  A scikit-learn Random Forest using 90 MFCC and spectral features.
15. **What are the audio results?**  The saved metrics report 85% accuracy on 20 selected test samples, with confusion matrix `[[9,1],[2,8]]` in REAL/FAKE order.
16. **Why not claim 85% audio accuracy as robust?**  Twenty test items are too few to establish generalization; source selection, split independence and external replication have not been audited.
17. **What is model calibration?** Calibration checks whether predicted probabilities match observed class frequencies on a defined population. DeepGuard implements offline temperature scaling for its image model and only enables it after separate source-disjoint evaluation passes its recorded NLL and Brier non-regression gate. The current project has no eligible calibration/evaluation dataset or active artifact, so outputs are still uncalibrated.
18. **Can the softmax score be called probability of forgery?**  No. It is a raw model output and may be uncalibrated, domain-sensitive or wrong.
19. **What metrics matter in forensic screening?**  False positive and false negative rates, class-wise precision/recall, ROC/PR behavior, threshold sensitivity and generalization, with dataset and conditions disclosed.
20. **What does ROC-AUC below 0.5 suggest here?**  The saved image score indicates poor ranking on that small test set; it does not justify a useful detector claim.
21. **How could you improve validation?**  Create an identity/source-disjoint train/validation/test protocol, publish a source manifest, add varied codecs/manipulations, lock thresholds before testing and evaluate on independent datasets.
22. **What is domain shift?**  A change between training and deployment data, such as new generators, codecs, cameras, speakers or compression, that can reduce model performance.
23. **Why is the model version important?**  It ties an output to the checkpoint, architecture, preprocessing and code used, helping reproduce or audit the result.
24. **Does Grad-CAM prove the model used a specific artifact?**  No. It is a saliency visualization and its faithfulness must itself be tested; it is not causal proof.

## Digital forensics and evidence handling

25. **Why preserve the original upload?**  To maintain an unchanged source for later verification and to avoid analysis transformations altering the only copy.
26. **Why create a working copy?**  Analysis libraries may decode, resize or derive artifacts; the separate copy keeps these operations away from the preserved original.
27. **What does SHA-256 establish?**  It establishes whether bytes currently hash to a recorded digest, subject to cryptographic assumptions. It does not establish authorship, authenticity or lawful acquisition.
28. **How is integrity checked?**  The service hashes the preserved original and working copy and compares them with the acquisition digest; reports indicate verified or unverified state.
29. **What happens when verification fails?**  It is reported as `INTEGRITY_UNVERIFIED`; the system should not silently assume the analyzed bytes equal the acquired bytes.
30. **What is chain of custody?**  A timestamped record of acquisition, access, analysis and export actions linked with event hashes and prior-event references.
31. **What does a valid custody hash chain prove?**  It verifies event contents and ordering in the snapshot being checked; it does not prove no final event was deleted or the database was never replaced.
32. **How can terminal deletion be detected?**  Periodically anchor a signed chain checkpoint outside the database in trusted, independently controlled storage.
33. **Does missing EXIF prove editing?**  No. Many normal applications strip metadata; missing metadata is non-diagnostic by itself.
34. **Does a suspicious URL score prove a scam?**  No. It is a heuristic indicator; legitimate URLs may share lexical patterns.
35. **Does the URL analyzer browse the target site?**  No. It analyzes the submitted URL text and avoids network fetching in the current endpoint.
36. **Does APK static analysis prove malware?**  No. It inspects static package properties; permissions and strings require context, and dynamic behavior is not observed.
37. **What does OCR uncertainty mean?**  The OCR engine may misread or omit characters, especially under blur, low resolution or unsupported language; extracted text should be checked against the source image.
38. **Why is video frame sampling a limitation?**  It analyzes selected frames rather than every instant, so brief events or synchronization errors may be missed.

## Explainability, fusion and uncertainty

39. **What is evidence normalization?**  It maps diverse modality outputs into a shared structure without erasing source reports or inventing missing values.
40. **How are findings categorized?**  As supporting, contradicting, non-diagnostic or unknown, with the source observation and interpretation kept separate.
41. **Why expose `NOT_ASSESSED` reliability?**  It prevents missing reliability estimates from being mistaken for high confidence.
42. **How does fusion work?**  It correlates compatible categorical observations and retains modality-specific outputs and contradictions.
43. **Why not average all modality scores?**  Scores may target different events and use different data, scales and calibration; averaging them has no validated statistical meaning.
44. **What is an engineering score?**  A transparent heuristic aggregation designed for system use, not a statistically calibrated forensic probability. This project does not claim a validated global engineering score.
45. **Why is evidence quality `UNASSESSED`?**  There is no validated quality scoring procedure configured; integrity alone does not measure diagnostic quality.
46. **Why is uncertainty `NOT_QUANTIFIED`?**  The project does not have an empirically validated uncertainty model or calibration set, so a numeric value would be misleading.
47. **What is the default final assessment?**  `INCONCLUSIVE` unless a non-empty written analyst interpretation accompanies an allowed controlled assessment.
48. **Why separate observation, interpretation and conclusion?**  The reader can distinguish what was measured, why it might matter and who made the final judgment.

## Security, API and database

49. **How are passwords stored?**  With Argon2 password hashing; the original password is not stored.
50. **How is authentication represented?**  A signed JWT bearer token with a 60-minute expiry and per-token `jti`.
51. **How does logout invalidate a JWT?**  The API stores its `jti` in a revocation table and rejects that token on later authenticated requests.
52. **What authorization model is implemented?** Owners and administrators manage cases and team membership; analyst members can contribute; reviewers can read and export. New registrations are analyst accounts. A trusted local operator provisions administrators; organization-wide user administration is not exposed.
53. **Why protect `/storage`?**  Generated artifacts may reveal submitted evidence; the route validates safe path shape, requires a token and checks evidence/case ownership.
54. **What does CORS do?**  It restricts browser origins that can make cross-origin requests; it is not authentication or a substitute for server authorization.
55. **How is the JWT secret managed?**  From `DEEPGUARD_SECRET_KEY` when configured; local runs create a private persistent key ignored by Git. Production requires a managed secret.
56. **How is the database schema updated?** Alembic applies checked-in revisions through `0009_finding_reviews` at startup. The original baseline preserves existing rows; migration tests cover fresh and legacy-schema upgrades.
57. **What is a path-traversal control in artifact serving?**  The route rejects dot segments/absolute paths, restricts artifact groups and hash directories, resolves the path under the storage root, and then checks case ownership.
58. **What is SSRF and why is it relevant?**  Server-side request forgery tricks a server into fetching attacker-chosen addresses. The URL analysis endpoint avoids fetching submitted URLs, so it does not perform that network request.
59. **What security work remains?**  Durable background jobs and progress, per-job process isolation/resource budgets, a shared production rate limiter, production TLS/storage policy, account recovery/MFA, secret rotation and independent security testing.

## API and data model

60. **What is the purpose of `/health/detailed`?**  It reports database/storage readiness and optional dependency, system tool and model-file presence without exposing local paths; it does not validate model accuracy.
61. **Which records are relational?**  Users, cases, analyses, audit logs, revoked tokens, evidence, custody events and report snapshots.
62. **Are findings stored in a separate table?**  No. They are stored in normalized JSON/source result/report snapshots, which is simpler but less queryable.
63. **How does report generation avoid inconsistent conclusions?**  It creates one report snapshot; JSON and PDF use that snapshot, and HTML renders from the hash-verified JSON snapshot.
64. **How are reports protected?**  The API checks ownership and recorded SHA-256 before JSON/PDF export; exports append a custody event.
65. **What does `/openapi.json` provide?**  The generated machine-readable API schema used by Swagger UI at `/docs`.

## Limitations, ethics and future scope

66. **Is DeepGuard AI ready for law enforcement decisions?**  No. It is an academic prototype with weak/small or missing modality evaluations, uncalibrated outputs and incomplete production controls.
67. **What ethical risks exist?**  False accusations, domain bias, privacy exposure and over-reliance on model output. Human review, access control and clear uncertainty are essential.
68. **What is the most important future research task?**  Build representative identity-disjoint benchmark datasets and externally validate each modality and threshold before making performance claims.
69. **What is the most important deployment task?**  Add durable analysis jobs and per-job parser isolation/resource budgets, move in-process throttles to a shared limiter, then verify TLS, managed secrets, storage retention and backups in the deployment environment.
70. **What is the main contribution of this project?**  A case-based, multimodal engineering workflow that joins evidence identity, analysis, categorical correlation, custody and restrained reporting, while making scientific limits visible.
71. **How does voice interaction work?**  The browser records only after the analyst starts it, local whisper.cpp transcribes the WAV, the analyst reviews the transcript, the configured chat model answers, and Windows System.Speech can play the reply. It is turn-based, not real-time speech-to-speech.
72. **Does voice audio go to a hosted speech provider?**  No. The transcription and speech synthesis routes use local components and report `cloud_fallback: false`; temporary audio is not retained. Chat text follows the configured provider policy, and an externally configured provider requires explicit per-message consent.
73. **How do you check assistant readiness?**  `GET /api/chat/voice/status` reports transcription and speech component availability. An authenticated `POST /api/chat/diagnostics/check` separately checks provider connectivity, model availability and, when requested, a small generation.
74. **What was verified for the voice assistant?**  Local Ollama generation and a Windows TTS→Whisper round trip passed; the Playwright microphone flow uses mocked browser APIs. A live microphone recording should be demonstrated on the presentation machine.
75. **Can DeepGuard screen a browser call for synthetic media?**  It has an experimental browser monitor for user-shared call audio and optional sampled video frames. The current audio and image prototype models are uncalibrated and have not been validated on live calls; these signals cannot prove a call is AI-generated or a caller is genuine.
76. **How do you avoid treating the live warning as a verdict?**  The interface calls high results possible synthetic signals, labels scores uncalibrated, and recommends independent verification for consequential requests. The separate video path samples frames and does not perform caller identification or audio-video lip-sync analysis.
77. **What is in the case evidence package?**  A case snapshot, evidence manifest, saved analysis JSON, hash-checked forensic report JSON/PDF, custody snapshot, examiner review history, and bundle manifest. Original evidence files are excluded unless the examiner explicitly opts in. An Ed25519 signature is optional and must be verified with a separately trusted public key; no external custody checkpoint is supplied by default.
78. **What does the C2PA check prove?**  It can report that a manifest is present and surface validator findings. The validator is optional, remote fetching is disabled, and this integration reports signer trust as `NOT_ASSESSED`; absent credentials do not prove a file is fake.
79. **What do the evaluation confidence intervals mean?**  They are Wilson intervals for binomial metrics and assume independent samples. They do not account for shared source videos or speakers, and they are not confidence that an individual file is fake.
80. **Was the conversational AI fine-tuned to guarantee genuine forensic answers?**  No. It uses the configured local language model, authorized read-only retrieval, stricter evidence/uncertainty instructions, and a footer listing evidence IDs returned by lookup tools. Prompting and retrieval improve traceability but do not guarantee correctness. Fine-tuning is deferred until a rights-cleared, examiner-reviewed corpus and held-out grounding benchmark exist.
