# DeepGuard AI datasets

This directory contains prototype datasets. These files are not a verified benchmark corpus and must not be redistributed or used for new model training until source terms are checked.

## Image prototype

The project contains 200 train/validation/test frame images. Filenames encode source-video identities, and known IDs overlap between existing splits. No image source/license manifest is recorded. The current split is not an independent evaluation set.

Build a candidate split without changing the existing data:

```powershell
.\.venv\Scripts\python.exe evaluation\build_source_disjoint_split.py
```

The generated `datasets/source_disjoint_candidate/dataset_manifest.json` records source IDs and SHA-256 values, but leaves rights status unverified. Add authoritative source citations and rights/consent terms before training.

## Audio prototype

`audio/metadata.json` contains 200 sample records with `source`, `speaker_id`, `attack_id`, and `subset` fields. The sources include ASVspoof and Voice Conversion Challenge families. It does not record source URLs/citations or license/consent terms. Sample rows must be checked against authoritative dataset terms.

Build a speaker-disjoint candidate split without changing the original audio:

```powershell
.\.venv\Scripts\python.exe evaluation\build_audio_source_disjoint_split.py
```

The generated `datasets/audio_source_disjoint_candidate/dataset_manifest.json` includes hashes and split identities and marks rights as unverified. The selected corpus is small and does not hold attack methods or source families out.

## Research safeguards

- Keep the original sample files and current evaluation artifacts unchanged.
- Do not mark license/provenance fields `VERIFIED` without recorded authoritative evidence.
- Preserve a sequestered test set and split by source identity, not by individual frame or clip.
- Record file hashes, labels, source IDs, license terms, class definitions, selection rules, preprocessing version, and split membership.
- Report per-modality sample size, false positives/negatives, calibration status, uncertainty, and limitations.
- Route/API tests do not establish model performance.
