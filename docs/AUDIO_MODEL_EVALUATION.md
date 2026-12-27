# Audio Model Evaluation

## Pipeline audit

The runtime classifier is a scikit-learn `RandomForestClassifier` using a 90-value vector: means and standard deviations of 20 MFCCs and their deltas, plus mean/std spectral centroid, bandwidth, rolloff, zero-crossing rate, and RMS. `librosa.load(..., sr=16000, mono=True)` resamples and downmixes input before feature extraction. The saved joblib model does not document its checkpoint digest in the metric artifact. Probabilities are raw and not calibrated.

## Recorded prototype result

`ai_engine/audio/models/audio_classifier_metrics.json` records 20 test samples and confusion matrix `[[9, 1], [2, 8]]` with class order REAL, FAKE:

| Metric | Value |
|---|---:|
| Accuracy | 17/20 = 85.0% |
| Precision, FAKE | 8/9 = 88.9% |
| Recall, FAKE | 8/10 = 80.0% |
| F1, FAKE | 84.2% |
| Recall, REAL / specificity | 9/10 = 90.0% |
| False positive rate | 1/10 = 10.0% |
| False negative rate | 2/10 = 20.0% |
| 95% Wilson interval for accuracy | 64.0%–94.8% |

The interval captures binomial sampling uncertainty only. A 20-sample result is highly imprecise and does not characterize field-call performance.

## Validity and limitations

The metrics JSON describes a selected ASVspoof 2021 DF subset. The bundled `datasets/audio/metadata.json` instead lists three source families: 97 ASVspoof, 46 VCC2018, and 57 VCC2020 samples. The saved test sample identities, data manifest hash, speaker/attack split, and exact training command are not present in that metrics file, so the recorded result cannot be reproduced from the current artifact alone. It must not be presented as a verified speaker-disjoint or independent evaluation.

The currently available candidate builder groups by dataset family and speaker, but the seed-42 test run still places 17 attack IDs in multiple splits. It also does not hold an entire source family out. No analysis by language, accent, codec, microphone, compression, or background noise is recorded. Synthetic benchmark data do not establish how this detector behaves on consented operational calls.

## Training decision

No retraining was performed because local rights and lineage remain unverified and the existing metrics do not identify a reproducible, leakage-resistant test set. After verifying sample permissions and labels, use:

```powershell
.\.venv\Scripts\python.exe .\scripts\create_splits.py --modality audio --seed 42
$env:DEEPGUARD_AUDIO_DATASET_ROOT = '.\datasets\audio_source_disjoint_candidate'
.\.venv\Scripts\python.exe .\ai_engine\audio\train_classifier.py
```

Before using that training command, change the split design to hold attack families and ideally source corpora out, or explicitly describe the weaker scope. Evaluate a baseline and the current Random Forest on a frozen test set; include class metrics, false-alert/miss rates, uncertainty intervals clustered by speaker, and subgroup results across speakers, codecs, recording devices, and noise. Do not use the reported probability as calibrated forensic confidence.
