# Model Documentation and Validation Status

## Interpretation rules

DeepGuard outputs are prototype model outputs, heuristic observations or engineering measurements. A raw score is not a calibrated probability of manipulation, fraud or malware. The normalized result sets calibrated probability to `null` unless a compatible, independently evaluated calibrated output is explicitly available. An image temperature-scaling workflow is implemented, but there is currently no active calibration artifact or rights-verified, source-disjoint calibration/evaluation dataset; the current runtime status is `NOT_CONFIGURED`. Audio, video, heuristic modalities and case fusion have no modality-specific calibration artifact. Image heatmaps are saliency aids, not causal proof. See [Model calibration workflow](CALIBRATION.md).

## Image deepfake classifier

- Architecture: transfer-learning ResNet18 using the torchvision default pretrained weights; 224×224 input.
- Training script: `ai_engine/training/train_deepfake.py`; seed 42 in code; batch size 8; 8 classifier-head epochs and up to 12 last-block fine-tuning epochs; AdamW; inverse-frequency class-weighted cross-entropy; weight decay 0.0001; early-stopping patience 4. Image augmentation includes horizontal flip, small rotation and color jitter. `DATASET_ROOT` can select an external train/validation/test tree; all splits must contain both non-empty classes with a consistent label mapping. The script records split class counts and computes balanced accuracy and PR-AUC where defined.
- Saved run record: 140 training, 30 validation and 30 test images. A current file audit found zero exact SHA-256 duplicates but found filename-encoded source-video IDs shared across train/validation/test. The recorded test set is not source-disjoint, so its metrics may reflect leakage; the upstream source manifest and license inventory are not present. The training and validation tools now flag/reject recognized cross-split ID overlap.
- The recorded run used CPU. A complete checkpoint/pretrained-weight hash registry and calibrated threshold justification are not recorded. The trainer now requires a verified dataset manifest and writes a candidate model under `output/models/image/`, avoiding replacement of the served checkpoint.
- Recorded test metrics: accuracy 0.566667; fake precision 0.600; fake recall 0.400; fake F1 0.480; ROC-AUC 0.453333; confusion matrix `[[11,4],[9,6]]` in REAL/FAKE order. Thus the saved evaluation includes 4 false positives and 9 false negatives.
- Image classification and Grad-CAM each cache their model once per process; Grad-CAM requests are serialized because its hooks keep per-request activation state. Restart the API after replacing weights. The checkpoint is a research/demo artifact. These results are weak, small-sample and not externally validated. Do not use it for an operational forensic decision.
- Grad-CAM and image forensics artifacts may be returned by the existing pipeline. Explanation fidelity and out-of-domain behavior have not been evaluated.

## Audio spoof classifier

- Architecture: scikit-learn `RandomForestClassifier`; 90 MFCC/spectral features; saved classifier under `ai_engine/audio/models/`.
- Training code uses 300 trees, maximum depth 12, minimum leaf size 2, balanced classes and random state 42. The saved metrics state 160 train / 20 validation / 20 test samples out of 200 selected samples. `datasets/audio/metadata.json` has source-family, speaker, attack, and subset fields; exact source citations and license/consent terms remain absent.
- The saved 0.85 accuracy and confusion matrix `[[9,1],[2,8]]` in REAL/FAKE order came from a sample-level random split. It is not a speaker-held-out result.
- The updated trainer requires the verified source and license manifest, verifies sample hashes and speaker-disjoint splits, and writes a candidate under `output/models/audio/`. No retraining was performed because data rights are not verified.
- The small selected sample count, old sample-level split, and no calibration procedure make the saved score experimental only. No claim of benchmark-level performance is made.
- Existing feature visualization includes waveform, spectrogram and MFCC images where the engine completes successfully. Per-segment classifier attribution has not been validated.

## Other modality logic

| Modality | Method class | Validation state |
|---|---|---|
| Video | Frame sampling, frame-level image model and temporal aggregation/heuristics | No independent video benchmark metrics were found in the project evaluation artifacts. `VALIDATION_NOT_AVAILABLE`. |
| Live browser call audio/video | Existing 90-feature audio Random Forest applied to rolling four-second PCM windows; optional every-three-second JPEG face crops use the ResNet18 image prototype | Experimental only. Existing audio evaluation is 20 selected samples and neither speaker-disjoint nor representative of live-call codecs/noise; image evaluation is small and weak. Scores are raw and uncalibrated; warnings are not confirmed deepfakes. The feature does not establish caller identity. |
| URL | Local URL syntax, lexical and risk heuristics | No calibrated classifier, external reputation feed evaluation or independent labeled benchmark recorded. Heuristic score only. |
| APK | Static archive, manifest, permission, string and parser-derived signals | No labeled APK test set/metrics recorded. Static indicators are not a malware verdict. |
| OCR/text | OCR plus rule/indicator analysis | No labeled OCR/scam benchmark, language-specific calibration or OCR confidence evaluation recorded. |
| Provenance | Hash and metadata extraction/heuristics | Measurement/metadata pipeline, not a trained attribution model. Metadata alone does not establish editing history. |

## Missing model card fields

The repository does not contain a single immutable release model card with checkpoint checksum registry, full dataset licenses/provenance, subject-disjoint evaluation protocol, full hardware/software lockfile, threshold-selection rationale, external replication, calibration set or drift monitoring. The API reports `VALIDATION_NOT_AVAILABLE`, `CALIBRATION_NOT_AVAILABLE`, `NOT_REPORTED`, `UNASSESSED` or `null` when fields are absent; do not fill them by assumption.
