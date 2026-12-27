# Forensic Methodology

## Purpose and examiner role

DeepGuard AI assists with organizing digital evidence and surfacing technical observations. It does not make an autonomous legal finding. An examiner should preserve the submitted source, verify integrity, inspect the source report and visual/signal artifacts, consider alternative explanations, and document the basis and uncertainty of any assessment.

## Evidence lifecycle

1. Associate evidence with an owned case (when applicable) and record acquisition time, uploader, original filename, MIME information and byte count.
2. Copy the original to the private evidence vault without transformation; compute SHA-256.
3. Create a separate working copy and verify its hash against the original before analysis.
4. Run the selected modality pipeline against the working copy. Keep generated analysis artifacts separate from the original.
5. Record the modality response, a normalized evidence result, and a hash-linked custody event.
6. For an export, verify authorization and the stored report/evidence hash before returning bytes; append an export event.

The URL route preserves and hashes the literal submitted URL as a reference object. It does not retrieve page content. Its output therefore cannot be interpreted as a dynamic website inspection.

## Observation, interpretation and conclusion

- **Observation:** a measured or reported value (for example, file dimensions, a model score, or a URL token pattern).
- **Interpretation:** why that observation may matter, with competing explanations and diagnostic limits.
- **Conclusion:** a controlled analyst assessment based on the total evidence. Automated results alone stay inconclusive.

Normalized findings retain their source path, observation, effect category (`SUPPORTING`, `CONTRADICTING`, `NON_DIAGNOSTIC`, or `UNKNOWN`), reliability/significance availability and limitations. Where the source does not supply reliability or severity, the result says `NOT_ASSESSED`.

## Integrity and custody interpretation

SHA-256 equality means the currently examined bytes match the recorded digest with high cryptographic collision resistance; it does not establish authorship, acquisition legality or an artifact's truth. The working-copy comparison answers whether processing began from the same bytes. A hash-linked custody check verifies event contents and order present in the queried snapshot. Without a trusted external checkpoint, the chain cannot demonstrate that no terminal event was deleted or that the full database was never replaced.

## Modality boundaries

- **Image:** combine model output with file metadata and pixel/compression observations; an ELA/noise anomaly can result from benign transformations. Face absence or tiny/blurred faces reduce applicability.
- **Video:** frame sampling is partial temporal coverage. Frame-level model scores do not establish continuous-video validity; codec, variable FPS, short duration and absent audio may constrain interpretation.
- **Audio:** MFCC/spectral features and prototype classification can be domain-sensitive to speaker, channel, codec, noise and attack type. A waveform/spectrogram is descriptive, not proof.
- **URL:** lexical/structural indicators identify patterns for review; benign sites can share those patterns. No network fetch or current reputation result is produced by this endpoint.
- **APK:** static indicators are not execution behavior. Permissions alone do not prove maliciousness; no sandbox detonation is performed.
- **Text/OCR:** OCR can omit, substitute or misread characters. Extracted scam terms are indicators; context and language matter.
- **Provenance:** missing or inconsistent metadata can follow ordinary export/edit/transfer. Metadata does not prove manipulation or source identity.

For image provenance, an optional local `c2patool` inspection reports embedded Content Credentials and bounded validation codes. Remote manifest and OCSP fetching are disabled for this request. The tool's report is retained as a separate observation; DeepGuard does not equate a present manifest with a trusted creator, and absent credentials are not a manipulation finding. A trust conclusion requires an explicitly defined and maintained trust policy; this integration currently reports trust as `NOT_ASSESSED`.

## Fusion

Fusion preserves modality-specific outputs and correlates compatible observations. It does not average raw probabilities from models with different targets, data or calibration. Contradictions are surfaced. A statistically meaningful fusion probability requires joint representative data, defined dependency assumptions, calibration and validation; those conditions are not met here.

## Quality and uncertainty

Integrity status and evidence quality are separate. The current normalized service reports quality as `UNASSESSED` and uncertainty as `NOT_QUANTIFIED` unless the engine supplies relevant coverage. The offline evaluation utility can report Wilson intervals for binomial metrics; these assume independent samples and do not account for source/speaker clustering. The final report lists missing calibration, unvalidated modalities, evidence quality gaps and source-analysis limitations.
