# Model calibration audit and workflow

## Audit conclusion

DeepGuard currently has **no active calibration artifact** and no eligible, rights-reviewed, source-disjoint calibration and evaluation manifests. The application must therefore withhold calibrated probabilities. The new authenticated `GET /api/calibration/status` endpoint reports status per modality instead of treating every output as a probability model.

The active image model is the ResNet-18 checkpoint `ai_engine/models/deepfake_resnet18_best.pth` (SHA-256 `b7def7974478e247f18f08a1be04a38977a85dfbfd05e76280624f7747139067`). Its class order is `fake=0`, `real=1`; prediction and evaluation code use the fake-class output consistently. The recorded 30-image test result is 56.7% accuracy, 40.0% fake recall, and ROC-AUC 0.453. The project documents filename-derived source-video overlap across train, validation, and test, and no upstream source/license inventory. These measurements are not an independent performance claim. Temperature scaling cannot repair weak class ranking or leakage.

The active audio model is a 90-feature RandomForest using 20 MFCCs, their deltas, and five spectral features with mean and standard deviation summaries. Its recorded evaluation uses 20 test samples from a 200-sample prototype dataset; the result is not speaker-disjoint. `predict_proba` is a model score, not a calibrated forensic probability. Video reports an arithmetic mean of up to 20 correlated image-frame scores; it has no video-level calibrator. URL, APK, text/OCR and provenance analysis use rules, indicators, or extraction observations and do not have probabilistic outputs to calibrate. Case fusion correlates exact normalized indicator text, preserves modality scores, and produces no joint probability.

No calibration was fitted from the bundled data, and no licensed dataset was downloaded or added. The readiness states are:

| Modality | Status | Reason |
| --- | --- | --- |
| Image | `NOT_CONFIGURED` unless a compatible signed artifact is present | No eligible calibration/evaluation manifests or active artifact |
| Video | `INSUFFICIENT_DATA` | Correlated frame aggregation; no independent video-level evaluation |
| Audio | `INSUFFICIENT_DATA` | No speaker-disjoint calibration/evaluation artifact |
| URL, APK, TEXT, PROVENANCE | `NOT_APPLICABLE` | Rules, observations, or extraction rather than probabilistic models |
| Case fusion | `INSUFFICIENT_DATA` | Categorical correlation only; no evaluated joint model |

## Image calibration workflow

Temperature scaling fits one positive scalar by minimizing cross-entropy on logits from a dedicated calibration split. It does not change class ranking. Inference applies the scalar to logits and runs softmax once. Raw softmax scores remain explicitly uncalibrated; fitted parameters do not affect inference until independent evaluation passes the recorded gate.

Each manifest must identify its dataset and split and include human-reviewed rights metadata, a path relative to the dataset root, a `fake` or `real` label, and a source-group ID for each image. Source IDs should represent shared origins such as a video, subject, recording session, or original-image family. Every pair of training, calibration, and evaluation splits must have distinct split IDs, no overlapping source IDs, and no duplicate image SHA-256 values. The loader's structural minimum is two samples and both classes. The project fit/evaluation gate is stricter: each calibration and independent evaluation split must contain at least **50 samples per class and 10 distinct source groups per class**. Training data is recorded for leakage checks but is not used as the temperature-fit or final-evaluation split. Rights fields are recorded human attestations; the software does not verify licenses, labels, or whether source IDs truly represent independent origins.

The 50-sample/10-source-group floors are conservative admission checks, not a power calculation or proof of scientific adequacy. Passing them does not establish population representativeness, independence, adequate accuracy, or forensic validity. A split below the floor is rejected before fitting or model inference; evaluation leaves the signed artifact in `INSUFFICIENT_DATA` and records the specific shortfall. The floors are code policy and are not relaxed by small demo/test datasets.

The example below is intentionally unverified and cannot be used until replaced with reviewed project data:

```json
{
  "dataset_id": "REPLACE_WITH_REVIEWED_DATASET_ID",
  "split_id": "REPLACE_WITH_UNIQUE_SPLIT_ID",
  "rights_status": "UNVERIFIED",
  "rights_reference": "REPLACE_WITH_LICENSE_OR_CONSENT_RECORD",
  "rights_verified_by": "REPLACE_WITH_REVIEWER",
  "rights_verified_at": "REPLACE_WITH_ISO_8601_DATE_OR_TIMESTAMP",
  "records": [
    {"path": "fake/source-a/frame-001.jpg", "label": "fake", "source_id": "source-a"},
    {"path": "real/source-b/image-001.jpg", "label": "real", "source_id": "source-b"}
  ]
}
```

Before running the CLI, set a private `DEEPGUARD_CALIBRATION_SIGNING_KEY` of at least 32 UTF-8 bytes in the local `.env` file. Generate a random value locally, keep it out of source control and logs, and use the same key for fit, evaluation, and API processes. An artifact with a missing or invalid HMAC-SHA256 signature is rejected. Changing the key invalidates existing artifacts; recreate them through the workflow. The signature protects artifact integrity and does not prove dataset rights or the truth of recorded metrics.

Fit and evaluate from the repository root. The manifest and dataset stay outside the repository:

```powershell
\.venv\Scripts\python.exe -m ai_engine.calibration fit `
  --dataset-root "D:\reviewed-image-data" `
  --training-manifest "D:\reviewed-image-data\training.json" `
  --calibration-manifest "D:\reviewed-image-data\calibration.json"

\.venv\Scripts\python.exe -m ai_engine.calibration evaluate `
  --dataset-root "D:\reviewed-image-data" `
  --training-manifest "D:\reviewed-image-data\training.json" `
  --evaluation-manifest "D:\reviewed-image-data\evaluation.json"
```

Fit writes a signed artifact at `output/calibration/image_temperature_v1.json` with status `INSUFFICIENT_DATA`; calibrated output remains withheld. Fit requires a calibration split that meets the 50-per-class and 10-source-groups-per-class floors. Evaluation revalidates the training manifest against its recorded SHA-256 and checks all three splits again; the independent evaluation split must meet the same floors before any evaluation inference is run. It records NLL, fake-class Brier score, equal-width fake-class ECE, accuracy, fake precision/recall/F1, ROC-AUC, confusion matrix, class counts, and reliability bins, before and after scaling. `CALIBRATED` requires the independent NLL and Brier scores not to regress by more than `1e-9`; otherwise the signed result is `EVALUATION_FAILED`. Passing this narrow gate is not evidence of generalization, adequate accuracy, or forensic validity. Review all metrics and data-domain limits.

The JSON artifact is bound to the model identifier and version, checkpoint SHA-256, class order, and preprocessing version. It is read as JSON only. Inference requires valid artifact integrity, exact model compatibility, and completed independent evaluation. It withholds the calibrated probability for pending, invalid, mismatched, or failed artifacts. No absolute sample paths, source IDs, or per-sample hashes are returned by the status endpoint; reports include split identifiers, counts, and manifest hashes for auditability.

Set `DEEPGUARD_IMAGE_CALIBRATION_PATH` consistently if using an artifact outside the default location. Restart the API process after fitting or evaluating so it reads the current artifact and signing key.

## Status API and reports

After authentication, call:

```http
GET /api/calibration/status
Authorization: Bearer <access_token>
```

The response separates probability applicability from readiness and includes modality-specific reason and next action. Image status includes checkpoint identity, preprocessing, class mapping, artifact integrity, split identifiers/counts, and fit/evaluation metrics when present. Audio and video identify their current model/score construction and missing validation data. Rule-based modalities report `NOT_APPLICABLE`; case fusion reports that no joint score is calculated. Evidence history and HTML/PDF/JSON reports preserve canonical status and available calibration metadata.

Canonical statuses are `NOT_CONFIGURED`, `INVALID_ARTIFACT`, `MODEL_MISMATCH`, `INSUFFICIENT_DATA`, `EVALUATION_FAILED`, `CALIBRATED`, and `NOT_APPLICABLE`. Older stored records are translated to these statuses during normalization.

## Operational limits

- Rights and label metadata are supplied by a human reviewer; they are not externally verified by the software.
- Temperature scaling adjusts probability sharpness but cannot improve ranking, accuracy, dataset representativeness, evidence quality, or forensic validity.
- Image, video, audio and fusion outputs are not calibrated until each has a model-specific source-disjoint workflow and independently evaluated artifact.
- Rule-based outputs and OCR confidence must remain separate from probabilities of fraud, malware, or manipulation.
- Keep manifests, rights records, and evaluation records under the institution's data-governance process. The artifact intentionally stores summary metadata and cryptographic hashes rather than sample paths.
