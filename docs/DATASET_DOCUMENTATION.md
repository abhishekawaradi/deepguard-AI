# Dataset Documentation

## Corpus inventory

| Modality | Repository material | Provenance state | Safe use |
|---|---|---|---|
| Image deepfake | 200 frame images: train 70 fake/70 real, validation 15/15, test 15/15 | Existing splits share filename-encoded source-video IDs; no upstream citation/license manifest was found | Existing metrics are provisional. Use the source-disjoint candidate builder after source rights are documented. |
| Audio spoof | 200 selected WAV samples with `source`, `speaker_id`, `attack_id`, and `subset` in `datasets/audio/metadata.json`; source families include ASVspoof and VCC 2018/2020 | Speaker/source-family metadata exists; authoritative URLs/citations and license/consent terms are absent | Existing 160/20/20 sample-level metrics are not independent speaker-held-out results. Build the speaker-disjoint candidate before any retraining. |
| Video | Uploaded files and sampled frames flow through the existing video pipeline | No independent labeled benchmark artifact | Do not infer video accuracy from image metrics. |
| URL, APK, OCR/text, provenance | Local heuristic/static-feature pipelines | No labeled benchmark corpus and no independent metrics | Report `VALIDATION_NOT_AVAILABLE`; do not infer detection accuracy from route tests. |

## Candidate split generation

The image builder is `evaluation/build_source_disjoint_split.py`. It groups connected source/target IDs found in filenames, writes a new candidate folder, hashes every copied sample, and preserves the original folders. `evaluation/build_audio_source_disjoint_split.py` uses the recorded dataset source plus speaker ID to keep speaker groups within one split and records attack IDs that cross splits. Both builders deliberately set license/provenance state to unverified when source terms are absent.

The training/evaluation paths reject missing or unverified manifests, unsafe paths, changed hashes, split leakage, and missing class labels. Training writes candidate model outputs to `output/models/`; it does not replace the live prototype checkpoint.

The image temperature-scaling CLI additionally requires at least 50 samples and 10 distinct source groups per class in each calibration and independent evaluation split. These software floors prevent tiny manifests from being labeled calibrated; they are not a scientific power analysis and do not prove that samples are truly independent or representative. Source-group IDs must be reviewed and reflect shared origins such as source video, subject, recording session, or original-image family. Small synthetic fixtures exercise workflow mechanics only and cannot be used to create an accepted production calibration artifact.

## Recorded prototype metrics

`evaluation/results/image_evaluation.json` records 30 test frames, 56.7% accuracy, 40.0% fake recall, and ROC-AUC 0.453. The known source-ID overlap makes the test split non-independent. Do not use these values as performance claims.

`ai_engine/audio/models/audio_classifier_metrics.json` records a sample-level 160/20/20 split and 85.0% accuracy on 20 test clips. Speaker/attack metadata in `datasets/audio/metadata.json` shows that the saved result did not come from the newer speaker-grouped protocol. It is not a calibrated or independent performance estimate.

New evaluations through `evaluation/metrics.py` also report balanced accuracy, both classes' precision/recall/F1, false-positive and false-negative rates, and Wilson 95% intervals for binomial metrics. When fake-class scores are supplied, they add ROC-AUC, average precision, Brier score, log loss and a 10-bin equal-width reliability/ECE summary. The intervals assume independent samples and do not account for video-source or speaker clustering. These additions do not retroactively make the saved prototype test sets independent or validate the models.

## Rights and validation gate

The provenance material present in this repository is the per-sample audio metadata; it identifies dataset families and speakers but does not contain license records or source citations. Image frames similarly have no rights manifest. Before training or performance claims, record the authoritative dataset citation/URL, exact license or consent terms, acquisition date, class and attack definitions, sample hashes, preprocessing, exclusions, and split memberships. Verify the terms for each dataset separately; do not infer permissions from filenames or benchmark names.

After rights review, use a source-disjoint sequestered test set, evaluate each modality independently, and report confusion matrices, class-level precision/recall, ROC/PR metrics with sample counts, uncertainty intervals, calibration data/status, and limits on generalization. Keep calibration data separate from training and testing. No current score should be presented as calibrated forensic confidence.
