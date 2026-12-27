# Dataset Quality and Split Report

Generated 2026-12-12 with `scripts/audit_duplicates.py` and `scripts/clean_dataset.py`. Detailed machine outputs are `evaluation/results/duplicate_audit.json`, `dataset_quality_report.json`, and `clean_sample_manifest.json`. The scripts did not modify source media.

## Existing repository layout

- 640 supported media paths were inspected: 400 JPG paths, 200 WAV files, and 40 MP4 files.
- The existing image split has 140 train, 30 validation, and 30 test images, balanced by folder label.
- There are 200 exact duplicate groups between the 200-image pool under `datasets/image` and the copies in the model split folders. These are copies across directory layouts; they are not 200 independent observations.
- 12 filename-derived source video IDs occur across more than one of train/validation/test. The current image test set therefore fails the source-disjoint criterion.
- No cross-source image near-duplicate candidates were returned by the 64-bit difference hash audit at Hamming distance ≤6 after exact duplicates and images sharing recognized source IDs were excluded. This is a heuristic screen, not proof that near duplicates are absent.
- The audio set has 200 samples with `source::speaker_id` metadata and 61 groups. No legal permission or sample-lineage check is encoded by the metadata.
- The raw-video folder has 40 files. The current quality checker did not decode them; these are marked `NOT_VALIDATED`.
- No labeled URL dataset is present. Dedicated video/scam folders are empty. No separately rights-documented APK, OCR, or provenance evaluation corpus is registered.

## Candidate split builder smoke runs

The reproducible builders were executed into temporary validation directories and those candidate copies were removed after their manifests were inspected. Original source files were not changed.

| Modality | Seed | Group rule | Train | Validation | Test | Structural result | Remaining issue |
|---|---:|---|---:|---:|---:|---|---|
| Image | 42 | Connected source/target video IDs extracted from frame names | 140 (70 real, 70 fake) | 20 (10/10) | 40 (20/20) | No recognized source identity crossed splits | Only 10 connected identity groups; rights and actual lineage unverified. |
| Audio | 42 | `source::speaker_id` with fixed-seed group shuffle | 96 (39 real, 57 fake) | 56 (34/22) | 48 (27/21) | Speaker groups disjoint | 17 attack IDs occur across splits; source families are not held out; rights unverified. |

The candidate manifests use seed 42 and record per-sample SHA-256 values. The destination directories are not retained by this report; rerun `scripts/create_splits.py` to recreate them. The image builder's structural pass is only as reliable as filename-derived IDs. Unknown IDs must remain unknown and cannot be assumed independent.

## Data cleaning report

The read-only quality pass validated 600 JPG/WAV paths structurally and marked 40 MP4 files `NOT_VALIDATED` because no video decoder check is configured in that script. It detected 200 exact-duplicate groups, 12 current image split overlaps, and zero recognized unknown source identities after parsing the local FaceForensics-style video filenames. Rights remain `UNVERIFIED`. `clean_sample_manifest.json` is only a file-integrity candidate list; it is not an approved training or evaluation manifest.

## Required before evaluation

1. Match every file to a documented upstream version and record access/consent evidence.
2. Verify labels and manipulation-family metadata against original source records.
3. Review near-duplicate candidate pairs and validate video decode/frame extraction.
4. Hold out source videos/persons and, for audio, speaker, attack family, and preferably source dataset family.
5. Freeze the split, preprocessing, checkpoint, and threshold before accessing a test set.
6. Keep a final test set sequestered and produce results from a reproducible command after the manifest passes the rights gate.
