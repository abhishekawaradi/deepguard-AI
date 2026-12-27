from pathlib import Path
from threading import Lock
from typing import Any

import torch
import torch.nn as nn
import logging
from PIL import Image
from torchvision import models, transforms

from ai_engine.calibration.core import (
    MODEL_IDENTIFIER,
    calibration_artifact_path,
    checkpoint_sha256,
    inspect_calibration_artifact,
    preprocessing_version,
    temperature_scaled_probabilities,
)

logger = logging.getLogger(__name__)


class DeepfakeClassifier:
    """
    DeepGuard AI trained image deepfake classifier.

    Uses the trained ResNet-18 model produced by
    train_deepfake.py.
    """

    def __init__(
        self,
        model_path: Path | None = None
    ):

        if model_path is None:
            model_path = (
                Path(__file__).resolve().parent
                / "deepfake_resnet18_best.pth"
            )

        self.model_path = Path(model_path).expanduser().resolve()

        self.device = torch.device(
            "cuda"
            if torch.cuda.is_available()
            else "cpu"
        )

        self.model = None
        self.class_names = [
            "fake",
            "real"
        ]

        self.image_size = 224
        self.transform = self._build_transform()
        self.model_name = "ResNet18"
        self.model_version = "NOT_REPORTED"
        self.model_identifier = MODEL_IDENTIFIER
        self.checkpoint_sha256: str | None = None
        self._checkpoint_signature: tuple[int, int] | None = None
        self.calibration_path = calibration_artifact_path()

        self.model_status = (
            "MODEL_NOT_LOADED"
        )

        self._load_model()

    def _load_model(self) -> None:

        if not self.model_path.exists():

            self.model_status = (
                "MODEL_NOT_FOUND"
            )

            return

        try:

            stat = self.model_path.stat()
            self._checkpoint_signature = (stat.st_size, stat.st_mtime_ns)
            self.checkpoint_sha256 = checkpoint_sha256(self.model_path)
            checkpoint = torch.load(
                self.model_path,
                map_location=self.device,
                weights_only=True
            )

            class_names = checkpoint.get("class_names", self.class_names)
            if class_names != ["fake", "real"]:
                raise ValueError("Image checkpoint class mapping must be ['fake', 'real'].")
            self.class_names = list(class_names)

            image_size = checkpoint.get("image_size", 224)
            if isinstance(image_size, bool) or not isinstance(image_size, int) or not 32 <= image_size <= 2048:
                raise ValueError("Image checkpoint preprocessing size is invalid.")
            self.image_size = image_size
            self.transform = self._build_transform()
            model_name = checkpoint.get("model_name", "ResNet18")
            self.model_name = str(model_name)[:100]
            model_version = checkpoint.get("model_version", checkpoint.get("version", "NOT_REPORTED"))
            self.model_version = str(model_version)[:100] if model_version else "NOT_REPORTED"

            model = models.resnet18(
                weights=None
            )

            input_features = (
                model.fc.in_features
            )

            model.fc = nn.Sequential(
                        nn.Dropout(p=0.40),
                     nn.Linear(input_features, 2)
                    )

            model.load_state_dict(
                checkpoint[
                    "model_state_dict"
                ]
            )

            model = model.to(
                self.device
            )

            model.eval()

            self.model = model

            self.model_status = "READY"

        except Exception:

            self.model_status = (
                "MODEL_LOAD_ERROR"
            )

            # Model load failures are surfaced through the safe model status;
            # the API logger records request-level diagnostics separately.
            logger.exception("Image classifier checkpoint failed validation or loading")

    def _build_transform(self):
        return transforms.Compose([
            transforms.Resize((self.image_size, self.image_size)),
            transforms.ToTensor(),
            transforms.Normalize(
                mean=[0.485, 0.456, 0.406],
                std=[0.229, 0.224, 0.225],
            ),
        ])

    @property
    def preprocessing_version(self) -> str:
        return preprocessing_version(self.image_size)

    def calibration_status(self) -> dict[str, Any]:
        return inspect_calibration_artifact(
            checkpoint_hash=self.checkpoint_sha256,
            class_names=self.class_names,
            preprocessing=self.preprocessing_version,
            model_identifier=self.model_identifier,
            model_version=self.model_version,
            artifact_path=self.calibration_path,
        )

    def checkpoint_is_current(self) -> bool:
        """Invalidate the process cache when the configured checkpoint bytes change."""
        try:
            stat = self.model_path.stat()
        except OSError:
            return self._checkpoint_signature is None
        signature = (stat.st_size, stat.st_mtime_ns)
        if self._checkpoint_signature != signature:
            return False
        try:
            return checkpoint_sha256(self.model_path) == self.checkpoint_sha256
        except OSError:
            return False

    def predict_logits(self, image_path: Path) -> list[float]:
        """Return logits before softmax for local calibration/evaluation only."""
        image_path = Path(image_path)
        if self.model is None:
            raise RuntimeError("The image classifier checkpoint is not available.")
        if not image_path.is_file():
            raise FileNotFoundError("Image input is unavailable.")
        with Image.open(image_path) as source:
            tensor = self.transform(source.convert("RGB")).unsqueeze(0).to(self.device)
        with torch.inference_mode():
            logits = self.model(tensor)
        if logits.ndim != 2 or logits.shape != (1, len(self.class_names)) or not torch.isfinite(logits).all():
            raise RuntimeError("The image classifier returned invalid logits.")
        return [float(value) for value in logits[0].detach().cpu().tolist()]

    def predict(
        self,
        image_path: Path
    ) -> dict[str, Any]:

        image_path = Path(
            image_path
        )

        if not image_path.exists():

            raise FileNotFoundError(
                f"Image not found: "
                f"{image_path}"
            )

        if self.model is None:
            calibration = self.calibration_status()

            return {
                "status": self.model_status,
                "prediction": None,
                "fake_probability": None,
                "real_probability": None,
                "model_status":
                    self.model_status,
                "model": self.model_name,
                "model_identifier": self.model_identifier,
                "model_version": self.model_version,
                "checkpoint_sha256": self.checkpoint_sha256,
                "preprocessing_version": self.preprocessing_version,
                "calibrated": False,
                "calibrated_probability": None,
                "calibration_status": calibration["status"],
                "calibration": calibration,
                "interpretation":
                    "The trained deepfake model "
                    "could not be loaded."
            }

        try:
            logits = self.predict_logits(image_path)
            raw_probabilities = torch.softmax(torch.tensor(logits, device="cpu"), dim=0)

            fake_index = (
                self.class_names.index(
                    "fake"
                )
            )

            real_index = (
                self.class_names.index(
                    "real"
                )
            )

            fake_probability = float(
                raw_probabilities[
                    fake_index
                ].item()
            )

            real_probability = float(
                raw_probabilities[
                    real_index
                ].item()
            )

            prediction_index = int(torch.argmax(raw_probabilities).item())

            prediction = (
                self.class_names[
                    prediction_index
                ]
            )

            calibration = self.calibration_status()
            calibrated_probabilities = None
            calibrated_probability = None
            if calibration["status"] == "CALIBRATED" and calibration["artifact_compatible"]:
                scaled = temperature_scaled_probabilities([logits], calibration["temperature"])[0]
                calibrated_probabilities = {
                    self.class_names[index]: round(float(value), 6)
                    for index, value in enumerate(scaled)
                }
                calibrated_probability = calibrated_probabilities["fake"]

            return {
                "status": "READY",
                "prediction": prediction,
                "fake_probability":
                    round(
                        fake_probability,
                        6
                    ),
                "real_probability":
                    round(
                        real_probability,
                        6
                    ),
                "model_status":
                    self.model_status,
                "device":
                    str(self.device),
                "model": self.model_name,
                "model_identifier": self.model_identifier,
                "model_version": self.model_version,
                "checkpoint_sha256": self.checkpoint_sha256,
                "preprocessing_version": self.preprocessing_version,
                "output_type": "softmax_from_model_logits",
                "calibrated": calibration["status"] == "CALIBRATED" and calibration["artifact_compatible"],
                "calibrated_probability": calibrated_probability,
                "calibrated_fake_probability": calibrated_probability,
                "calibrated_real_probability": (
                    calibrated_probabilities.get("real") if calibrated_probabilities else None
                ),
                "calibrated_probabilities": calibrated_probabilities,
                "calibration_status": calibration["status"],
                "calibration": calibration,
                "interpretation":
                    (
                        "Model-based classification "
                        "result. This probability is "
                        "specific to the trained "
                        "prototype model and should "
                        "not be interpreted as a "
                        "forensic certainty."
                    )
            }

        except Exception:

            return {
                "status":
                    "INFERENCE_ERROR",
                "prediction": None,
                "fake_probability": None,
                "real_probability": None,
                "model_status":
                    self.model_status,
                "calibrated": False,
                "calibrated_probability": None,
                "calibration_status": "NOT_CONFIGURED",
                "calibration": self.calibration_status(),
                "error": "Image inference failed. Check the server logs for the request diagnostic.",
            }


_CLASSIFIER_CACHE: dict[str, DeepfakeClassifier] = {}
_CLASSIFIER_CACHE_LOCK = Lock()


def _get_classifier(model_path: Path | None = None) -> DeepfakeClassifier:
    """Load each configured checkpoint once per process, including device placement."""
    requested_path = model_path or Path(__file__).resolve().parent / "deepfake_resnet18_best.pth"
    checkpoint_path = Path(requested_path).expanduser().resolve()
    cache_key = str(checkpoint_path)
    with _CLASSIFIER_CACHE_LOCK:
        classifier = _CLASSIFIER_CACHE.get(cache_key)
        if classifier is None or not classifier.checkpoint_is_current():
            classifier = DeepfakeClassifier(model_path=checkpoint_path)
            _CLASSIFIER_CACHE[cache_key] = classifier
    return classifier


def run_deepfake_classification(
    image_path: Path,
    model_path: Path | None = None
) -> dict[str, Any]:
    return _get_classifier(model_path).predict(image_path)
