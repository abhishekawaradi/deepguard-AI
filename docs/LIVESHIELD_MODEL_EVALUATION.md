# LiveShield model evaluation

## Current model behavior

Live video uses OpenCV Haar frontal-face detection, chooses the largest detected face, and runs the existing DeepGuard image classifier on one crop. It samples one frame about every three seconds in the current UI. It does not track a face or model temporal artifacts. Live audio converts selected audio to mono 16 kHz PCM16, buffers four-second windows, and calls the existing DeepGuard audio classifier every two seconds. Both paths reuse research prototypes already in the repository; no new model weights were downloaded or trained for LiveShield.

Raw classifier values use fixed 0.20/0.80 display thresholds in the existing live helpers. They are not calibrated probabilities, do not share a validated scale, and are not fused. The UI reports potential signals only. A high score is not a deepfake finding and a low score is not proof of authenticity.

## Evaluation status

No independent LiveShield call dataset, operational call study, per-condition evaluation, end-to-end latency distribution, confidence interval, or false-alert rate has been produced. Existing image/audio metrics described elsewhere in the project are small prototype metrics and do not validate LiveShield in real calls. They must not be presented as LiveShield accuracy.

## Recommended evaluation protocol

1. Obtain written rights and participant consent for genuine and manipulated recordings; freeze a versioned manifest with source hashes and labels.
2. Group splits by person/identity, source recording, speaker, device session, and manipulation family before extracting frames or windows. Do not split adjacent frames/windows across train and test.
3. Predefine in-scope manipulations, exclusions, minimum quality rules, thresholds, warning policy, and metrics before opening the test set.
4. Include real calls and legally authorized manipulations across identities, accents, lighting, camera quality, skin tones, resolutions, codecs, background noise, device microphones, packet loss, variable frame rate, and network delay.
5. Report per-modality precision/recall/F1, false-positive and false-negative rates, calibration plots and proper scoring rules where probabilities are claimed, abstention/insufficient-evidence rate, per-condition metrics, clustered confidence intervals, and a complete error analysis.
6. Measure capture-to-result end-to-end latency distributions, frame drops, audio-window age, CPU/memory, and failure rates on named hardware and browsers. Server processing time alone is not end-to-end latency.
7. Have independent examiners review blinded cases and measure agreement. Freeze model artifacts and threshold configuration for the test.
8. Keep LiveShield experimental until an independent, representative evaluation supports clearly scoped claims. Re-evaluate after model or pipeline changes.

Never train on the final evaluation set, use synthetic-only validation, or interpret model confidence as certainty. See [testing](LIVESHIELD_TESTING.md) and [limitations](LIVESHIELD_LIMITATIONS.md).
