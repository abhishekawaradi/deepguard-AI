# Image Model Evaluation

## Model and preprocessing audit

The current image classifier is a ResNet18 with a two-logit head and dropout (`p=0.40`). Its checkpoint class order is `fake`, `real`; the saved evaluation artifact reports numeric labels `0=REAL`, `1=FAKE`. The inference transform resizes to 224×224, converts to RGB/tensor, and applies ImageNet mean/std normalization. Checkpoint loading verifies the class order and image size. The checkpoint digest is available at runtime, but the saved metric artifact does not bind its results to a source-disjoint manifest hash.

## Recorded prototype result

`evaluation/results/image_evaluation.json` reports 30 test frames: 15 real and 15 fake. From its confusion matrix (`TN=11, FP=4, FN=9, TP=6`):

| Metric | Value |
|---|---:|
| Accuracy | 17/30 = 56.7% |
| Precision, FAKE | 6/10 = 60.0% |
| Recall, FAKE | 6/15 = 40.0% |
| F1, FAKE | 48.0% |
| Recall, REAL / specificity | 11/15 = 73.3% |
| False positive rate | 4/15 = 26.7% |
| False negative rate | 9/15 = 60.0% |
| ROC-AUC | 0.4533 (recorded artifact) |
| 95% Wilson interval for accuracy | 39.2%–72.6% |

The confidence interval describes binomial sampling uncertainty only. It does not correct for correlated frames, source overlap, selection bias, or label errors.

## Validity and limitations

The audit found 12 filename-derived source video IDs shared across train/validation/test. The source pool and split directories also contain 200 exact duplicate image pairs. The reported test result therefore is not an independent source-disjoint evaluation. No validated baseline comparison, external test set, subgroup analysis, or checkpoint-bound metric reproduction is recorded. The 30-frame result is weak, the fake recall is low, and the AUC is below chance in this small sample; do not describe this classifier as reliable or as independently validated.

## Training decision

No retraining was performed. The checked-in dataset files have no verified local license/consent record, and the image source and label provenance are incomplete. A candidate source-group split command is available after rights review:

```powershell
.\.venv\Scripts\python.exe .\scripts\create_splits.py --modality image --seed 42
```

The training/evaluation entry point additionally requires a dataset manifest with verified rights and provenance. The held-out test must remain untouched through model selection. After those gates, compare ResNet18 against a simple frequency/texture baseline and report class-wise confusion counts, precision, recall, F1, false-positive/negative rates, ROC/PR curves, clustered uncertainty intervals, and the exact checkpoint/data-manifest hashes. Current raw scores are not calibrated forensic confidence.
