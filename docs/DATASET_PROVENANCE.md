# Dataset Provenance Registry

The machine-readable inventory is [provenance_registry.json](../datasets/provenance_registry.json). It records repository-observed counts and upstream source references without treating filename similarity or metadata labels as proof of origin. The inventory was inspected on 2026-12-12. No local dataset entry has verified permission, consent, and sample lineage; redistribution is not cleared.

## What is present

| Local material | Observed files | Labels and metadata | Provenance / rights status |
|---|---:|---|---|
| `datasets/image` plus `train`, `validation`, `test` | 400 JPG paths; 200 byte-identical groups link the source pool to the split tree | Folder labels; split counts are 70/70 train, 15/15 validation, 15/15 test | Names resemble FaceForensics-style frames. Exact source, access approval, sample labels, and terms for this copy are unverified. |
| `datasets/audio` | 200 WAV files | 100 real / 100 fake; 61 speaker groups; 65 attack IDs | `metadata.json` names 97 ASVspoof, 46 VCC2018, 57 VCC2020 records. Sample-level lineage and local permission are unverified. |
| `datasets/faceforensics_raw` | 40 MP4 files | 20 in `original_sequences`, 20 in `manipulated_sequences` | Directory structure resembles FaceForensics, but repository records do not establish origin or access approval. Video decoding was not validated. |
| `datasets/scam`, `datasets/video` | 0 media files in their class folders | No labeled examples | No local benchmark. |
| URL, APK, OCR/text, provenance | 0 separately registered labeled benchmark samples | No local benchmark | Evaluation requires rights-cleared labeled data and ground truth. |

Upstream source details are in the registry. The official [FaceForensics terms](https://kaldir.vc.in.tum.de/faceforensics/webpage/FaceForensics_TOS.pdf) require approved access and limit use to non-commercial research and education. The [ASVspoof 2021 page](https://www.asvspoof.org/index2021.html) states an Open Data Commons Attribution License for its challenge databases. VCC2018 challenge rules describe registration/password-controlled access, and the University of Edinburgh repository record reports CC BY 4.0. VCC2020 rules likewise describe controlled access. These upstream facts do not prove that this repository's files are those exact files, that access approval was granted, or that all conditions were met.

## Cleaning, manifests, and split commands

The audit commands preserve the input tree and write reports only:

```powershell
.\.venv\Scripts\python.exe .\scripts\audit_duplicates.py
.\.venv\Scripts\python.exe .\scripts\clean_dataset.py
```

Create candidate group-disjoint split directories (the destination must not already exist):

```powershell
.\.venv\Scripts\python.exe .\scripts\create_splits.py --modality image --seed 42
.\.venv\Scripts\python.exe .\scripts\create_splits.py --modality audio --seed 42
```

Both candidate builders set rights to unverified. The current model-training scripts fail closed until a manifest contains verified source terms and provenance. Do not edit that status to pass the gate without the actual rights evidence and a reviewer record.

## Dataset use decision

No new model training or data redistribution was performed. The bundled image/audio models remain prototypes; current evaluation results are not independent validation. The root `LICENSE` is empty and no project-wide redistribution license has been selected by the rights holder. Treat bundled media and weights as uncleared for public redistribution until each upstream permission and derived-model condition is reviewed.
