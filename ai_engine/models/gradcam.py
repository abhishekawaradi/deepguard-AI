from pathlib import Path
from threading import Lock
from typing import Any

import cv2
import numpy as np
import torch
import torch.nn as nn
from PIL import Image
from torchvision import models, transforms


class GradCAM:
    """
    Grad-CAM explainability for the DeepGuard AI
    ResNet-18 deepfake classifier.

    Produces a heatmap showing image regions that
    contributed to the model's prediction.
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

        self.model_path = Path(model_path)

        self.device = torch.device(
            "cuda"
            if torch.cuda.is_available()
            else "cpu"
        )

        self.class_names = [
            "fake",
            "real"
        ]

        self.image_size = 224

        self.transform = transforms.Compose([
            transforms.Resize(
                (
                    self.image_size,
                    self.image_size
                )
            ),
            transforms.ToTensor(),
            transforms.Normalize(
                mean=[
                    0.485,
                    0.456,
                    0.406
                ],
                std=[
                    0.229,
                    0.224,
                    0.225
                ]
            )
        ])

        self.model = None
        self.activations = None
        self.gradients = None

        self.model_status = (
            "MODEL_NOT_LOADED"
        )

        self._generation_lock = Lock()

        self._load_model()

    # ==================================================
    # Load trained ResNet-18
    # ==================================================

    def _load_model(self):

        if not self.model_path.exists():

            self.model_status = (
                "MODEL_NOT_FOUND"
            )

            return

        try:

            checkpoint = torch.load(
                self.model_path,
                map_location=self.device,
                weights_only=True
            )

            self.class_names = checkpoint.get(
                "class_names",
                self.class_names
            )

            self.image_size = checkpoint.get(
                "image_size",
                224
            )

            model = models.resnet18(
                weights=None
            )

            input_features = (
                model.fc.in_features
            )

            # IMPORTANT:
            # This MUST match the architecture used
            # during improved model training.
            model.fc = nn.Sequential(
                nn.Dropout(p=0.40),
                nn.Linear(
                    input_features,
                    2
                )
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

            # ResNet-18 final convolutional layer
            target_layer = (
                self.model.layer4[-1]
            )

            target_layer.register_forward_hook(
                self._forward_hook
            )

            target_layer.register_full_backward_hook(
                self._backward_hook
            )

            self.model_status = "READY"

        except Exception as error:

            self.model_status = (
                "MODEL_LOAD_ERROR"
            )

            print(
                "Grad-CAM model loading error:",
                error
            )

    # ==================================================
    # Forward hook
    # ==================================================

    def _forward_hook(
        self,
        module,
        input_data,
        output
    ):

        self.activations = output

    # ==================================================
    # Backward hook
    # ==================================================

    def _backward_hook(
        self,
        module,
        grad_input,
        grad_output
    ):

        if grad_output is not None:
            self.gradients = grad_output[0]

    # ==================================================
    # Generate Grad-CAM
    # ==================================================

    def generate(
        self,
        image_path: Path,
        output_path: Path
    ) -> dict[str, Any]:

        image_path = Path(
            image_path
        )

        output_path = Path(
            output_path
        )

        if not image_path.exists():

            raise FileNotFoundError(
                f"Image not found: "
                f"{image_path}"
            )

        if self.model is None:

            return {
                "status":
                    self.model_status,
                "heatmap": None
            }

        try:

            # --------------------------------------------------
            # Load original image
            # --------------------------------------------------

            original_image = Image.open(
                image_path
            ).convert("RGB")

            original_array = np.array(
                original_image
            )

            original_height, original_width = (
                original_array.shape[:2]
            )

            # --------------------------------------------------
            # Prepare model input
            # --------------------------------------------------

            input_tensor = self.transform(
                original_image
            )

            input_tensor = (
                input_tensor
                .unsqueeze(0)
                .to(self.device)
            )

            # --------------------------------------------------
            # Clear previous values
            # --------------------------------------------------

            self.activations = None
            self.gradients = None

            # --------------------------------------------------
            # Forward pass
            # --------------------------------------------------

            outputs = self.model(
                input_tensor
            )

            probabilities = torch.softmax(
                outputs,
                dim=1
            )

            predicted_index = int(
                torch.argmax(
                    probabilities,
                    dim=1
                ).item()
            )

            prediction = (
                self.class_names[
                    predicted_index
                ]
            )

            # --------------------------------------------------
            # Backward pass
            # --------------------------------------------------

            self.model.zero_grad(
                set_to_none=True
            )

            target_score = outputs[
                0,
                predicted_index
            ]

            target_score.backward()

            # --------------------------------------------------
            # Validate activations / gradients
            # --------------------------------------------------

            if self.activations is None:

                raise RuntimeError(
                    "Grad-CAM activations "
                    "were not captured."
                )

            if self.gradients is None:

                raise RuntimeError(
                    "Grad-CAM gradients "
                    "were not captured."
                )

            # --------------------------------------------------
            # Convert tensors to NumPy
            # --------------------------------------------------

            gradients = (
                self.gradients
                .detach()
                .cpu()
                .numpy()
            )

            activations = (
                self.activations
                .detach()
                .cpu()
                .numpy()
            )

            gradients = gradients[0]
            activations = activations[0]

            # --------------------------------------------------
            # Global average pooling of gradients
            # --------------------------------------------------

            weights = np.mean(
                gradients,
                axis=(1, 2)
            )

            # --------------------------------------------------
            # Weighted activation map
            # --------------------------------------------------

            cam = np.zeros(
                activations.shape[1:],
                dtype=np.float32
            )

            for channel in range(
                activations.shape[0]
            ):

                cam += (
                    weights[channel]
                    * activations[channel]
                )

            # --------------------------------------------------
            # ReLU
            # --------------------------------------------------

            cam = np.maximum(
                cam,
                0
            )

            # --------------------------------------------------
            # Normalize
            # --------------------------------------------------

            cam_min = float(
                cam.min()
            )

            cam_max = float(
                cam.max()
            )

            if cam_max > cam_min:

                cam = (
                    cam - cam_min
                ) / (
                    cam_max - cam_min
                )

            else:

                raise RuntimeError(
                    "Grad-CAM produced a "
                    "constant activation map."
                )

            # --------------------------------------------------
            # Resize heatmap
            # --------------------------------------------------

            cam = cv2.resize(
                cam,
                (
                    original_width,
                    original_height
                ),
                interpolation=cv2.INTER_LINEAR
            )

            heatmap = np.uint8(
                cam * 255
            )

            # --------------------------------------------------
            # Apply visualization
            # --------------------------------------------------

            heatmap_color = cv2.applyColorMap(
                heatmap,
                cv2.COLORMAP_JET
            )

            original_bgr = cv2.cvtColor(
                original_array,
                cv2.COLOR_RGB2BGR
            )

            overlay = cv2.addWeighted(
                original_bgr,
                0.55,
                heatmap_color,
                0.45,
                0
            )

            # --------------------------------------------------
            # Save output
            # --------------------------------------------------

            output_path.parent.mkdir(
                parents=True,
                exist_ok=True
            )

            success = cv2.imwrite(
                str(output_path),
                overlay
            )

            if not success:

                raise RuntimeError(
                    "Failed to save Grad-CAM "
                    "visualization."
                )

            # --------------------------------------------------
            # Probability
            # --------------------------------------------------

            probability = float(
                probabilities[
                    0,
                    predicted_index
                ].item()
            )

            return {

                "status": "READY",

                "prediction": prediction,

                "prediction_probability": round(
                    probability,
                    6
                ),

                "target_class_index":
                    predicted_index,

                "heatmap": str(
                    output_path
                ),

                "model_status":
                    self.model_status,

                "device":
                    str(self.device),

                "explanation":
                    (
                        "Grad-CAM highlights image "
                        "regions that contributed "
                        "to the selected ResNet-18 "
                        "classification."
                    )
            }

        except Exception as error:

            return {

                "status":
                    "GRADCAM_ERROR",

                "prediction": None,

                "prediction_probability": None,

                "heatmap": None,

                "error": str(error)

            }


_GRADCAM_CACHE: dict[str, GradCAM] = {}
_GRADCAM_CACHE_LOCK = Lock()


def _get_gradcam(model_path: Path | None = None) -> GradCAM:
    requested_path = model_path or Path(__file__).resolve().parent / "deepfake_resnet18_best.pth"
    checkpoint_path = Path(requested_path).expanduser().resolve()
    cache_key = str(checkpoint_path)
    with _GRADCAM_CACHE_LOCK:
        gradcam = _GRADCAM_CACHE.get(cache_key)
        if gradcam is None:
            gradcam = GradCAM(model_path=checkpoint_path)
            _GRADCAM_CACHE[cache_key] = gradcam
    return gradcam


def run_gradcam(
    image_path: Path,
    output_path: Path,
    model_path: Path | None = None
) -> dict[str, Any]:
    gradcam = _get_gradcam(model_path)
    # Grad-CAM stores activations/gradients on the instance and is not reentrant.
    with gradcam._generation_lock:
        return gradcam.generate(image_path=image_path, output_path=output_path)
