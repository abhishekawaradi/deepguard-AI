from pathlib import Path
import os
import sys
import json
import hashlib
import random
import time

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import DataLoader
from torchvision import datasets, transforms, models
from sklearn.metrics import (
    accuracy_score,
    precision_score,
    recall_score,
    f1_score,
    roc_auc_score,
    confusion_matrix,
    balanced_accuracy_score,
    precision_recall_curve,
    auc,
)


# ============================================================
# DeepGuard AI
# Improved Deepfake Image Classifier Training
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parents[2]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai_engine.dataset.split_validation import find_cross_split_source_overlap

DATASET_ROOT = Path(os.environ.get("DATASET_ROOT", PROJECT_ROOT / "datasets")).expanduser()
TRAIN_DIR = DATASET_ROOT / "train"
VAL_DIR = DATASET_ROOT / "validation"
TEST_DIR = DATASET_ROOT / "test"

MODEL_DIR = Path(os.environ.get(
    "DEEPGUARD_MODEL_OUTPUT_DIR",
    PROJECT_ROOT / "output" / "models" / "image",
)).expanduser().resolve()

MODEL_DIR.mkdir(
    parents=True,
    exist_ok=True
)


# ============================================================
# Configuration
# ============================================================

IMAGE_SIZE = 224

BATCH_SIZE = 8

# Maximum number of epochs for each phase.
HEAD_EPOCHS = 8
FINE_TUNE_EPOCHS = 12

# Learning rates.
HEAD_LEARNING_RATE = 1e-3
FINE_TUNE_LEARNING_RATE = 1e-5

# Regularization.
WEIGHT_DECAY = 1e-4

# Early stopping.
EARLY_STOPPING_PATIENCE = 4

# Fine-tuning strategy.
UNFREEZE_LAST_BLOCK = True

RANDOM_SEED = 42

NUM_WORKERS = 0

DEVICE = torch.device(
    "cuda"
    if torch.cuda.is_available()
    else "cpu"
)


# ============================================================
# Reproducibility
# ============================================================

random.seed(RANDOM_SEED)
np.random.seed(RANDOM_SEED)

torch.manual_seed(
    RANDOM_SEED
)

if torch.cuda.is_available():
    torch.cuda.manual_seed_all(
        RANDOM_SEED
    )


# ============================================================
# Image preprocessing
# ============================================================

train_transforms = transforms.Compose([
    transforms.Resize(
        (IMAGE_SIZE, IMAGE_SIZE)
    ),

    transforms.RandomHorizontalFlip(
        p=0.5
    ),

    transforms.RandomRotation(
        degrees=8
    ),

    transforms.ColorJitter(
        brightness=0.15,
        contrast=0.15,
        saturation=0.10,
        hue=0.02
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


evaluation_transforms = transforms.Compose([
    transforms.Resize(
        (IMAGE_SIZE, IMAGE_SIZE)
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


# ============================================================
# Dataset loading
# ============================================================

def load_datasets():

    for split_path in (TRAIN_DIR, VAL_DIR, TEST_DIR):
        if not split_path.is_dir():
            raise FileNotFoundError(
                f"Dataset split directory is missing: {split_path}. "
                "Set DATASET_ROOT to a directory containing train, validation, and test splits."
            )

    train_dataset = datasets.ImageFolder(
        TRAIN_DIR,
        transform=train_transforms
    )

    val_dataset = datasets.ImageFolder(
        VAL_DIR,
        transform=evaluation_transforms
    )

    test_dataset = datasets.ImageFolder(
        TEST_DIR,
        transform=evaluation_transforms
    )

    expected_classes = {"fake", "real"}
    for split_name, dataset in (("train", train_dataset), ("validation", val_dataset), ("test", test_dataset)):
        class_counts = {name: dataset.targets.count(dataset.class_to_idx[name]) for name in dataset.classes}
        if set(dataset.classes) != expected_classes or not dataset.samples or any(count == 0 for count in class_counts.values()):
            raise ValueError(
                f"The {split_name} split must contain non-empty fake/ and real/ class folders; "
                f"found classes={dataset.classes!r}, class_counts={class_counts!r}."
            )
        if dataset.class_to_idx != train_dataset.class_to_idx:
            raise ValueError(
                f"The {split_name} class mapping differs from train: {dataset.class_to_idx!r}."
            )

    source_id_overlaps = find_cross_split_source_overlap({
        "train": [path for path, _label in train_dataset.samples],
        "validation": [path for path, _label in val_dataset.samples],
        "test": [path for path, _label in test_dataset.samples],
    })
    if source_id_overlaps:
        examples = list(source_id_overlaps.items())[:8]
        raise ValueError(
            "Known source-video IDs cross train/validation/test splits. "
            "Rebuild source-disjoint splits before training; examples="
            f"{examples!r}."
        )

    dataset_root = TRAIN_DIR.parent
    manifest_path = dataset_root / "dataset_manifest.json"
    if not manifest_path.is_file():
        raise ValueError(
            "Training is blocked because dataset_manifest.json is missing. "
            "Record source, license/consent, and split provenance before training."
        )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("dataset_manifest.json is unreadable; training is blocked.") from exc
    if not isinstance(manifest, dict) or manifest.get("license_status") != "VERIFIED":
        raise ValueError(
            "Training is blocked until the dataset manifest records license_status=VERIFIED "
            "with supporting source and license information."
        )
    if manifest.get("source_provenance_status") != "VERIFIED":
        raise ValueError(
            "Training is blocked until source_provenance_status=VERIFIED is recorded in the dataset manifest."
        )

    source_records = manifest.get("source_records")
    if not isinstance(source_records, dict) or not source_records or any(
        not isinstance(record, dict)
        or record.get("license_status") != "VERIFIED"
        or not record.get("source_url_or_citation")
        or record.get("source_url_or_citation") == "NOT_RECORDED"
        or not record.get("license_or_terms")
        or record.get("license_or_terms") == "NOT_RECORDED"
        for record in source_records.values()
    ):
        raise ValueError(
            "Training is blocked until every dataset source has a citation and verified license/consent terms."
        )

    samples = manifest.get("samples")
    if not isinstance(samples, list) or not samples:
        raise ValueError("Training is blocked because the manifest sample inventory is missing.")
    expected_paths = {split: set() for split in ("train", "validation", "test")}
    for record in samples:
        relative = Path(str(record.get("path", "")))
        if relative.is_absolute() or ".." in relative.parts or len(relative.parts) < 3:
            raise ValueError("Training is blocked because the manifest contains an unsafe sample path.")
        split, label = relative.parts[:2]
        if split not in expected_paths or label not in expected_classes:
            raise ValueError(f"Training is blocked because the manifest path is invalid: {relative.as_posix()!r}.")
        normalized = relative.as_posix()
        if normalized in expected_paths[split]:
            raise ValueError(f"Training is blocked because the manifest repeats {normalized!r}.")
        expected_paths[split].add(normalized)
        sample_path = (dataset_root / relative).resolve()
        try:
            sample_path.relative_to(dataset_root.resolve())
        except ValueError as exc:
            raise ValueError("Training is blocked because a manifest path escapes the dataset root.") from exc
        if not sample_path.is_file():
            raise ValueError(f"Training is blocked because a listed sample is missing: {normalized}.")
        digest = hashlib.sha256(sample_path.read_bytes()).hexdigest()
        if digest != record.get("sha256"):
            raise ValueError(f"Training is blocked because a sample hash differs from the manifest: {normalized}.")
        if record.get("label") != label or not record.get("source_ids"):
            raise ValueError(f"Training is blocked because sample metadata is incomplete: {normalized}.")

    actual_paths = {
        "train": {Path(path).relative_to(dataset_root).as_posix() for path, _label in train_dataset.samples},
        "validation": {Path(path).relative_to(dataset_root).as_posix() for path, _label in val_dataset.samples},
        "test": {Path(path).relative_to(dataset_root).as_posix() for path, _label in test_dataset.samples},
    }
    if actual_paths != expected_paths:
        raise ValueError("Training is blocked because the manifest inventory does not match files on disk.")

    return (
        train_dataset,
        val_dataset,
        test_dataset
    )


# ============================================================
# Data loaders
# ============================================================

def create_loaders(
    train_dataset,
    val_dataset,
    test_dataset
):

    train_loader = DataLoader(
        train_dataset,
        batch_size=BATCH_SIZE,
        shuffle=True,
        num_workers=NUM_WORKERS
    )

    val_loader = DataLoader(
        val_dataset,
        batch_size=BATCH_SIZE,
        shuffle=False,
        num_workers=NUM_WORKERS
    )

    test_loader = DataLoader(
        test_dataset,
        batch_size=BATCH_SIZE,
        shuffle=False,
        num_workers=NUM_WORKERS
    )

    return (
        train_loader,
        val_loader,
        test_loader
    )


def class_balance_weights(dataset):
    """Return inverse-frequency weights in the dataset's class-index order."""
    counts = torch.bincount(
        torch.as_tensor(dataset.targets, dtype=torch.long),
        minlength=len(dataset.classes),
    )
    if len(counts) != 2 or torch.any(counts == 0):
        raise ValueError(f"Training data must contain both classes; counts={counts.tolist()}.")
    weights = counts.sum() / (len(counts) * counts.float())
    return weights.to(device=DEVICE, dtype=torch.float32)


# ============================================================
# Model creation
# ============================================================

def create_model():

    print()
    print("Creating pretrained ResNet-18...")

    model = models.resnet18(
        weights=models.ResNet18_Weights.DEFAULT
    )

    input_features = (
        model.fc.in_features
    )

    model.fc = nn.Sequential(
        nn.Dropout(
            p=0.40
        ),
        nn.Linear(
            input_features,
            2
        )
    )

    return model.to(
        DEVICE
    )


# ============================================================
# Freezing / fine-tuning
# ============================================================

def freeze_backbone(
    model
):

    for parameter in model.parameters():
        parameter.requires_grad = False

    for parameter in model.fc.parameters():
        parameter.requires_grad = True


def unfreeze_last_block(
    model
):

    # Keep the early ResNet feature extractor frozen.
    for parameter in model.parameters():
        parameter.requires_grad = False

    # Fine-tune the final residual block.
    for parameter in model.layer4.parameters():
        parameter.requires_grad = True

    # Always train the classifier.
    for parameter in model.fc.parameters():
        parameter.requires_grad = True


def count_trainable_parameters(
    model
):

    return sum(
        parameter.numel()
        for parameter in model.parameters()
        if parameter.requires_grad
    )


# ============================================================
# Training
# ============================================================

def train_one_epoch(
    model,
    loader,
    criterion,
    optimizer
):

    model.train()

    running_loss = 0.0
    correct = 0
    total = 0

    for images, labels in loader:

        images = images.to(
            DEVICE
        )

        labels = labels.to(
            DEVICE
        )

        optimizer.zero_grad()

        outputs = model(
            images
        )

        loss = criterion(
            outputs,
            labels
        )

        loss.backward()

        optimizer.step()

        running_loss += (
            loss.item()
            * images.size(0)
        )

        predictions = (
            outputs.argmax(
                dim=1
            )
        )

        correct += (
            predictions == labels
        ).sum().item()

        total += labels.size(0)

    if total == 0:
        return 0.0, 0.0

    epoch_loss = (
        running_loss / total
    )

    epoch_accuracy = (
        correct / total
    )

    return (
        epoch_loss,
        epoch_accuracy
    )


# ============================================================
# Validation
# ============================================================

def evaluate(
    model,
    loader,
    criterion
):

    model.eval()

    running_loss = 0.0

    all_labels = []
    all_predictions = []
    all_fake_probabilities = []

    with torch.no_grad():

        for images, labels in loader:

            images = images.to(
                DEVICE
            )

            labels = labels.to(
                DEVICE
            )

            outputs = model(
                images
            )

            loss = criterion(
                outputs,
                labels
            )

            probabilities = torch.softmax(
                outputs,
                dim=1
            )

            predictions = (
                outputs.argmax(
                    dim=1
                )
            )

            running_loss += (
                loss.item()
                * images.size(0)
            )

            all_labels.extend(
                labels.cpu().tolist()
            )

            all_predictions.extend(
                predictions.cpu().tolist()
            )

            # ImageFolder ordering:
            # 0 = fake
            # 1 = real
            #
            # Therefore fake probability
            # is probability index 0.
            all_fake_probabilities.extend(
                probabilities[:, 0]
                .cpu()
                .tolist()
            )

    if len(all_labels) == 0:
        return {
            "loss": 0.0,
            "accuracy": 0.0,
            "precision_fake": 0.0,
            "recall_fake": 0.0,
            "f1_fake": 0.0,
            "roc_auc": None,
            "pr_auc": None,
            "balanced_accuracy": None,
            "real_accuracy": 0.0,
            "fake_accuracy": 0.0,
            "confusion_matrix": [
                [0, 0],
                [0, 0]
            ]
        }

    labels_array = np.array(
        all_labels
    )

    predictions_array = np.array(
        all_predictions
    )

    fake_probabilities = np.array(
        all_fake_probabilities
    )

    # Convert ImageFolder labels:
    # fake=0, real=1
    #
    # Evaluation convention:
    # real=0, fake=1
    evaluation_labels = (
        1 - labels_array
    )

    evaluation_predictions = (
        1 - predictions_array
    )

    accuracy = accuracy_score(
        evaluation_labels,
        evaluation_predictions
    )

    precision = precision_score(
        evaluation_labels,
        evaluation_predictions,
        pos_label=1,
        zero_division=0
    )

    recall = recall_score(
        evaluation_labels,
        evaluation_predictions,
        pos_label=1,
        zero_division=0
    )

    f1 = f1_score(
        evaluation_labels,
        evaluation_predictions,
        pos_label=1,
        zero_division=0
    )

    try:
        roc_auc = roc_auc_score(
            evaluation_labels,
            fake_probabilities
        )
        precision_curve, recall_curve, _ = precision_recall_curve(
            evaluation_labels,
            fake_probabilities,
            pos_label=1,
        )
        pr_auc = auc(recall_curve, precision_curve)
    except ValueError:
        roc_auc = None
        pr_auc = None

    balanced_accuracy = balanced_accuracy_score(
        evaluation_labels,
        evaluation_predictions,
    )

    real_mask = (
        evaluation_labels == 0
    )

    fake_mask = (
        evaluation_labels == 1
    )

    real_accuracy = (
        float(
            np.mean(
                evaluation_predictions[
                    real_mask
                ]
                == evaluation_labels[
                    real_mask
                ]
            )
        )
        if np.any(real_mask)
        else 0.0
    )

    fake_accuracy = (
        float(
            np.mean(
                evaluation_predictions[
                    fake_mask
                ]
                == evaluation_labels[
                    fake_mask
                ]
            )
        )
        if np.any(fake_mask)
        else 0.0
    )

    matrix = confusion_matrix(
        evaluation_labels,
        evaluation_predictions,
        labels=[0, 1]
    )

    epoch_loss = (
        running_loss
        / len(all_labels)
    )

    return {
        "loss": float(epoch_loss),
        "accuracy": float(accuracy),
        "precision_fake": float(precision),
        "recall_fake": float(recall),
        "f1_fake": float(f1),
        "roc_auc": (
            float(roc_auc)
            if roc_auc is not None
            else None
        ),
        "pr_auc": float(pr_auc) if pr_auc is not None else None,
        "balanced_accuracy": float(balanced_accuracy),
        "real_accuracy": real_accuracy,
        "fake_accuracy": fake_accuracy,
        "confusion_matrix": matrix.tolist()
    }


# ============================================================
# Checkpoint
# ============================================================

def save_checkpoint(
    model,
    class_names,
    validation_metrics,
    path
):

    torch.save(
        {
            "model_state_dict":
                model.state_dict(),

            "class_names":
                class_names,

            "image_size":
                IMAGE_SIZE,

            "model_name":
                "ResNet18",

            "best_validation_accuracy":
                validation_metrics[
                    "accuracy"
                ],

            "best_validation_f1":
                validation_metrics[
                    "f1_fake"
                ],

            "best_validation_roc_auc":
                validation_metrics[
                    "roc_auc"
                ]
        },
        path
    )


# ============================================================
# Main
# ============================================================

def main():

    print()
    print("=" * 70)
    print(
        "DeepGuard AI - Improved Deepfake Classifier Training"
    )
    print("=" * 70)

    print()
    print(
        f"Device: {DEVICE}"
    )

    print(
        f"Image size: "
        f"{IMAGE_SIZE}x{IMAGE_SIZE}"
    )

    print(
        f"Batch size: {BATCH_SIZE}"
    )

    print(
        f"Head epochs: {HEAD_EPOCHS}"
    )

    print(
        f"Fine-tune epochs: "
        f"{FINE_TUNE_EPOCHS}"
    )

    print(
        f"Head learning rate: "
        f"{HEAD_LEARNING_RATE}"
    )

    print(
        f"Fine-tune learning rate: "
        f"{FINE_TUNE_LEARNING_RATE}"
    )

    # --------------------------------------------------------
    # Dataset
    # --------------------------------------------------------

    (
        train_dataset,
        val_dataset,
        test_dataset
    ) = load_datasets()

    print()
    print("DATASET")
    print("-" * 70)

    print(
        f"Training images: "
        f"{len(train_dataset)}"
    )

    print(
        f"Validation images: "
        f"{len(val_dataset)}"
    )

    print(
        f"Test images: "
        f"{len(test_dataset)}"
    )

    print(
        "Classes:",
        train_dataset.classes
    )

    if train_dataset.classes != [
        "fake",
        "real"
    ]:

        raise RuntimeError(
            "Unexpected class order. "
            f"Expected ['fake', 'real'], "
            f"got {train_dataset.classes}"
        )

    (
        train_loader,
        val_loader,
        test_loader
    ) = create_loaders(
        train_dataset,
        val_dataset,
        test_dataset
    )

    # --------------------------------------------------------
    # Model
    # --------------------------------------------------------

    model = create_model()

    criterion = nn.CrossEntropyLoss(weight=class_balance_weights(train_dataset))

    best_model_path = MODEL_DIR / "deepfake_resnet18_best.pth"

    history = []

    best_validation_f1 = -1.0
    best_validation_accuracy = -1.0

    epochs_without_improvement = 0

    start_time = time.time()

    # ========================================================
    # PHASE 1 - CLASSIFIER HEAD
    # ========================================================

    print()
    print("=" * 70)
    print("PHASE 1 - FROZEN BACKBONE")
    print("=" * 70)

    freeze_backbone(
        model
    )

    print(
        "Trainable parameters:",
        count_trainable_parameters(model)
    )

    optimizer = torch.optim.AdamW(
        filter(
            lambda parameter:
                parameter.requires_grad,
            model.parameters()
        ),
        lr=HEAD_LEARNING_RATE,
        weight_decay=WEIGHT_DECAY
    )

    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
        optimizer,
        mode="max",
        factor=0.5,
        patience=2
    )

    for epoch in range(
        HEAD_EPOCHS
    ):

        epoch_number = epoch + 1

        print()
        print(
            f"HEAD EPOCH "
            f"{epoch_number}/{HEAD_EPOCHS}"
        )

        train_loss, train_accuracy = (
            train_one_epoch(
                model,
                train_loader,
                criterion,
                optimizer
            )
        )

        validation = evaluate(
            model,
            val_loader,
            criterion
        )

        scheduler.step(
            validation["f1_fake"]
        )

        print(
            f"Train loss: "
            f"{train_loss:.4f}"
        )

        print(
            f"Train accuracy: "
            f"{train_accuracy * 100:.2f}%"
        )

        print(
            f"Validation loss: "
            f"{validation['loss']:.4f}"
        )

        print(
            f"Validation accuracy: "
            f"{validation['accuracy'] * 100:.2f}%"
        )

        print(
            f"Validation precision (FAKE): "
            f"{validation['precision_fake'] * 100:.2f}%"
        )

        print(
            f"Validation recall (FAKE): "
            f"{validation['recall_fake'] * 100:.2f}%"
        )

        print(
            f"Validation F1 (FAKE): "
            f"{validation['f1_fake'] * 100:.2f}%"
        )

        if validation["roc_auc"] is not None:

            print(
                f"Validation ROC-AUC: "
                f"{validation['roc_auc']:.4f}"
            )

        print(
            f"Validation REAL accuracy: "
            f"{validation['real_accuracy'] * 100:.2f}%"
        )

        print(
            f"Validation FAKE accuracy: "
            f"{validation['fake_accuracy'] * 100:.2f}%"
        )

        improved = (
            validation["f1_fake"]
            > best_validation_f1
        )

        if improved:

            best_validation_f1 = (
                validation["f1_fake"]
            )

            best_validation_accuracy = (
                validation["accuracy"]
            )

            epochs_without_improvement = 0

            save_checkpoint(
                model,
                train_dataset.classes,
                validation,
                best_model_path
            )

            print()
            print(
                "BEST MODEL SAVED"
            )

        else:

            epochs_without_improvement += 1

        history.append({
            "phase": "head",
            "epoch": epoch_number,
            "train_loss": train_loss,
            "train_accuracy": train_accuracy,
            "validation": validation
        })

        if (
            epochs_without_improvement
            >= EARLY_STOPPING_PATIENCE
        ):

            print()
            print(
                "Early stopping phase 1."
            )

            break

    # ========================================================
    # PHASE 2 - FINE TUNING
    # ========================================================

    if UNFREEZE_LAST_BLOCK:

        print()
        print("=" * 70)
        print("PHASE 2 - LAST BLOCK FINE-TUNING")
        print("=" * 70)

        unfreeze_last_block(
            model
        )

        print(
            "Trainable parameters:",
            count_trainable_parameters(model)
        )

        optimizer = torch.optim.AdamW(
            filter(
                lambda parameter:
                    parameter.requires_grad,
                model.parameters()
            ),
            lr=FINE_TUNE_LEARNING_RATE,
            weight_decay=WEIGHT_DECAY
        )

        scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
            optimizer,
            mode="max",
            factor=0.5,
            patience=2
        )

        epochs_without_improvement = 0

        for epoch in range(
            FINE_TUNE_EPOCHS
        ):

            epoch_number = epoch + 1

            print()
            print(
                f"FINE-TUNE EPOCH "
                f"{epoch_number}/{FINE_TUNE_EPOCHS}"
            )

            train_loss, train_accuracy = (
                train_one_epoch(
                    model,
                    train_loader,
                    criterion,
                    optimizer
                )
            )

            validation = evaluate(
                model,
                val_loader,
                criterion
            )

            scheduler.step(
                validation["f1_fake"]
            )

            print(
                f"Train loss: "
                f"{train_loss:.4f}"
            )

            print(
                f"Train accuracy: "
                f"{train_accuracy * 100:.2f}%"
            )

            print(
                f"Validation loss: "
                f"{validation['loss']:.4f}"
            )

            print(
                f"Validation accuracy: "
                f"{validation['accuracy'] * 100:.2f}%"
            )

            print(
                f"Validation precision (FAKE): "
                f"{validation['precision_fake'] * 100:.2f}%"
            )

            print(
                f"Validation recall (FAKE): "
                f"{validation['recall_fake'] * 100:.2f}%"
            )

            print(
                f"Validation F1 (FAKE): "
                f"{validation['f1_fake'] * 100:.2f}%"
            )

            if validation["roc_auc"] is not None:

                print(
                    f"Validation ROC-AUC: "
                    f"{validation['roc_auc']:.4f}"
                )

            print(
                f"Validation REAL accuracy: "
                f"{validation['real_accuracy'] * 100:.2f}%"
            )

            print(
                f"Validation FAKE accuracy: "
                f"{validation['fake_accuracy'] * 100:.2f}%"
            )

            improved = (
                validation["f1_fake"]
                > best_validation_f1
            )

            if improved:

                best_validation_f1 = (
                    validation["f1_fake"]
                )

                best_validation_accuracy = (
                    validation["accuracy"]
                )

                epochs_without_improvement = 0

                save_checkpoint(
                    model,
                    train_dataset.classes,
                    validation,
                    best_model_path
                )

                print()
                print(
                    "BEST MODEL SAVED"
                )

            else:

                epochs_without_improvement += 1

            history.append({
                "phase": "fine_tune",
                "epoch": epoch_number,
                "train_loss": train_loss,
                "train_accuracy": train_accuracy,
                "validation": validation
            })

            if (
                epochs_without_improvement
                >= EARLY_STOPPING_PATIENCE
            ):

                print()
                print(
                    "Early stopping phase 2."
                )

                break

    # ========================================================
    # LOAD BEST MODEL
    # ========================================================

    print()
    print("=" * 70)
    print("LOADING BEST MODEL")
    print("=" * 70)

    checkpoint = torch.load(
        best_model_path,
        map_location=DEVICE,
        weights_only=False
    )

    model.load_state_dict(
        checkpoint[
            "model_state_dict"
        ]
    )

    # ========================================================
    # FINAL TEST
    # ========================================================

    print()
    print("=" * 70)
    print("FINAL TEST EVALUATION")
    print("=" * 70)

    test_metrics = evaluate(
        model,
        test_loader,
        criterion
    )

    print()
    print(
        f"Test accuracy: "
        f"{test_metrics['accuracy'] * 100:.2f}%"
    )

    print(
        f"Test precision (FAKE): "
        f"{test_metrics['precision_fake'] * 100:.2f}%"
    )

    print(
        f"Test recall (FAKE): "
        f"{test_metrics['recall_fake'] * 100:.2f}%"
    )

    print(
        f"Test F1 (FAKE): "
        f"{test_metrics['f1_fake'] * 100:.2f}%"
    )

    if test_metrics["roc_auc"] is not None:

        print(
            f"Test ROC-AUC: "
            f"{test_metrics['roc_auc']:.4f}"
        )

    print(
        f"Test REAL accuracy: "
        f"{test_metrics['real_accuracy'] * 100:.2f}%"
    )

    print(
        f"Test FAKE accuracy: "
        f"{test_metrics['fake_accuracy'] * 100:.2f}%"
    )

    print()
    print("TEST CONFUSION MATRIX")
    print(
        "              predicted"
    )
    print(
        "              real  fake"
    )

    matrix = test_metrics[
        "confusion_matrix"
    ]

    print(
        f"actual real  "
        f"{matrix[0][0]:4}  "
        f"{matrix[0][1]:4}"
    )

    print(
        f"actual fake  "
        f"{matrix[1][0]:4}  "
        f"{matrix[1][1]:4}"
    )

    # ========================================================
    # SAVE HISTORY
    # ========================================================

    history_path = (
        MODEL_DIR
        / "deepfake_training_history.json"
    )

    training_summary = {

        "model": "ResNet18",

        "training_strategy":
            "transfer_learning_with_head_training_and_last_block_fine_tuning",

        "dataset":
            "DeepGuard AI FaceForensics++ prototype",

        "image_size":
            IMAGE_SIZE,

        "batch_size":
            BATCH_SIZE,

        "head_epochs":
            HEAD_EPOCHS,

        "fine_tune_epochs":
            FINE_TUNE_EPOCHS,

        "head_learning_rate":
            HEAD_LEARNING_RATE,

        "fine_tune_learning_rate":
            FINE_TUNE_LEARNING_RATE,

        "weight_decay":
            WEIGHT_DECAY,

        "early_stopping_patience":
            EARLY_STOPPING_PATIENCE,

        "device":
            str(DEVICE),

        "classes":
            train_dataset.classes,

        "train_images":
            len(train_dataset),

        "train_class_counts": {
            name: train_dataset.targets.count(train_dataset.class_to_idx[name])
            for name in train_dataset.classes
        },

        "validation_images":
            len(val_dataset),

        "validation_class_counts": {
            name: val_dataset.targets.count(val_dataset.class_to_idx[name])
            for name in val_dataset.classes
        },

        "test_images":
            len(test_dataset),

        "test_class_counts": {
            name: test_dataset.targets.count(test_dataset.class_to_idx[name])
            for name in test_dataset.classes
        },

        "best_validation_accuracy":
            best_validation_accuracy,

        "best_validation_f1":
            best_validation_f1,

        "test_results":
            test_metrics,

        "history":
            history,

        "training_time_seconds":
            time.time() - start_time,

        "limitations": [
            "Prototype trained on a small source-level dataset.",
            "Only 20 source videos are available.",
            "Test set contains 30 images.",
            "Results may not generalize to unseen datasets, codecs, manipulations or domains.",
            "Model probabilities are not calibrated forensic probabilities.",
            "Results should not be interpreted as definitive forensic certainty."
        ]
    }

    with open(
        history_path,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            training_summary,
            file,
            indent=4
        )

    # ========================================================
    # COMPLETE
    # ========================================================

    print()
    print("=" * 70)
    print("TRAINING COMPLETE")
    print("=" * 70)

    print()
    print(
        "Best model:"
    )

    print(
        best_model_path
    )

    print()
    print(
        "Training history:"
    )

    print(
        history_path
    )


if __name__ == "__main__":
    main()
