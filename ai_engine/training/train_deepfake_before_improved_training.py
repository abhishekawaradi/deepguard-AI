from pathlib import Path
import json
import time

import torch
import torch.nn as nn
from torch.utils.data import DataLoader
from torchvision import datasets, transforms, models


# ============================================================
# DeepGuard AI - Deepfake Image Classifier Training
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parents[2]

TRAIN_DIR = PROJECT_ROOT / "datasets" / "train"
VAL_DIR = PROJECT_ROOT / "datasets" / "validation"
TEST_DIR = PROJECT_ROOT / "datasets" / "test"

MODEL_DIR = PROJECT_ROOT / "ai_engine" / "models"

MODEL_DIR.mkdir(
    parents=True,
    exist_ok=True
)


# ============================================================
# Configuration
# ============================================================

IMAGE_SIZE = 224
BATCH_SIZE = 8
NUM_EPOCHS = 10
LEARNING_RATE = 0.0001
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


# ============================================================
# Model
# ============================================================

def create_model():

    print()
    print("Creating ResNet-18 model...")

    model = models.resnet18(
        weights=models.ResNet18_Weights.DEFAULT
    )

    input_features = (
        model.fc.in_features
    )

    model.fc = nn.Linear(
        input_features,
        2
    )

    return model.to(DEVICE)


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
    correct = 0
    total = 0

    real_correct = 0
    real_total = 0

    fake_correct = 0
    fake_total = 0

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

            real_mask = (
                labels == 0
            )

            fake_mask = (
                labels == 1
            )

            real_total += (
                real_mask.sum().item()
            )

            fake_total += (
                fake_mask.sum().item()
            )

            real_correct += (
                (
                    predictions[real_mask]
                    == labels[real_mask]
                ).sum().item()
            )

            fake_correct += (
                (
                    predictions[fake_mask]
                    == labels[fake_mask]
                ).sum().item()
            )

    epoch_loss = (
        running_loss / total
    )

    epoch_accuracy = (
        correct / total
    )

    real_accuracy = (
        real_correct / real_total
        if real_total > 0
        else 0.0
    )

    fake_accuracy = (
        fake_correct / fake_total
        if fake_total > 0
        else 0.0
    )

    return (
        epoch_loss,
        epoch_accuracy,
        real_accuracy,
        fake_accuracy
    )


# ============================================================
# Test evaluation
# ============================================================

def evaluate_test(
    model,
    loader,
    class_names
):

    model.eval()

    total = 0
    correct = 0

    confusion = [
        [0, 0],
        [0, 0]
    ]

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

            predictions = (
                outputs.argmax(
                    dim=1
                )
            )

            total += labels.size(0)

            correct += (
                predictions == labels
            ).sum().item()

            for actual, predicted in zip(
                labels.cpu().tolist(),
                predictions.cpu().tolist()
            ):

                confusion[
                    actual
                ][
                    predicted
                ] += 1

    accuracy = (
        correct / total
    )

    print()
    print("=" * 70)
    print("TEST RESULTS")
    print("=" * 70)

    print(
        f"Test accuracy: "
        f"{accuracy * 100:.2f}%"
    )

    print()
    print("CLASS NAMES")

    for index, name in enumerate(
        class_names
    ):

        print(
            f"{index}: {name}"
        )

    print()
    print("CONFUSION MATRIX")

    print(
        "              predicted"
    )

    print(
        "              real  fake"
    )

    print(
        f"actual real  "
        f"{confusion[0][0]:4}  "
        f"{confusion[0][1]:4}"
    )

    print(
        f"actual fake  "
        f"{confusion[1][0]:4}  "
        f"{confusion[1][1]:4}"
    )

    return {
        "accuracy": accuracy,
        "confusion_matrix": confusion
    }


# ============================================================
# Main
# ============================================================

def main():

    print()
    print("=" * 70)
    print("DeepGuard AI - Deepfake Classifier Training")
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
        f"Epochs: {NUM_EPOCHS}"
    )

    print(
        f"Learning rate: {LEARNING_RATE}"
    )

    # --------------------------------------------------------
    # Load datasets
    # --------------------------------------------------------

    (
        train_dataset,
        val_dataset,
        test_dataset
    ) = load_datasets()

    print()
    print("DATASET")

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

    print()
    print(
        "Classes:",
        train_dataset.classes
    )

    # --------------------------------------------------------
    # Create loaders
    # --------------------------------------------------------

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
    # Create model
    # --------------------------------------------------------

    model = create_model()

    criterion = nn.CrossEntropyLoss()

    optimizer = torch.optim.Adam(
        model.parameters(),
        lr=LEARNING_RATE
    )

    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
        optimizer,
        mode="min",
        factor=0.5,
        patience=2
    )

    # --------------------------------------------------------
    # Training
    # --------------------------------------------------------

    best_val_accuracy = 0.0

    best_model_path = (
        MODEL_DIR
        / "deepfake_resnet18_best.pth"
    )

    history = []

    start_time = time.time()

    for epoch in range(
        NUM_EPOCHS
    ):

        print()
        print(
            "=" * 70
        )

        print(
            f"Epoch "
            f"{epoch + 1}/{NUM_EPOCHS}"
        )

        train_loss, train_accuracy = (
            train_one_epoch(
                model,
                train_loader,
                criterion,
                optimizer
            )
        )

        (
            val_loss,
            val_accuracy,
            real_accuracy,
            fake_accuracy
        ) = evaluate(
            model,
            val_loader,
            criterion
        )

        scheduler.step(
            val_loss
        )

        print()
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
            f"{val_loss:.4f}"
        )

        print(
            f"Validation accuracy: "
            f"{val_accuracy * 100:.2f}%"
        )

        print(
            f"Real accuracy: "
            f"{real_accuracy * 100:.2f}%"
        )

        print(
            f"Fake accuracy: "
            f"{fake_accuracy * 100:.2f}%"
        )

        history.append({
            "epoch": epoch + 1,
            "train_loss": train_loss,
            "train_accuracy": train_accuracy,
            "validation_loss": val_loss,
            "validation_accuracy": val_accuracy,
            "real_accuracy": real_accuracy,
            "fake_accuracy": fake_accuracy
        })

        # Save best model.
        if val_accuracy > best_val_accuracy:

            best_val_accuracy = (
                val_accuracy
            )

            torch.save(
                {
                    "model_state_dict":
                        model.state_dict(),

                    "class_names":
                        train_dataset.classes,

                    "image_size":
                        IMAGE_SIZE,

                    "model_name":
                        "ResNet18",

                    "best_validation_accuracy":
                        best_val_accuracy
                },
                best_model_path
            )

            print()
            print(
                "BEST MODEL SAVED:"
            )

            print(
                best_model_path
            )

    # --------------------------------------------------------
    # Load best model
    # --------------------------------------------------------

    print()
    print(
        "=" * 70
    )

    print(
        "Loading best model..."
    )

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

    # --------------------------------------------------------
    # Test
    # --------------------------------------------------------

    test_results = evaluate_test(
        model,
        test_loader,
        train_dataset.classes
    )

    # --------------------------------------------------------
    # Save training history
    # --------------------------------------------------------

    history_path = (
        MODEL_DIR
        / "deepfake_training_history.json"
    )

    training_summary = {
        "model": "ResNet18",
        "dataset": "DeepGuard AI FaceForensics++ prototype",
        "image_size": IMAGE_SIZE,
        "batch_size": BATCH_SIZE,
        "epochs": NUM_EPOCHS,
        "learning_rate": LEARNING_RATE,
        "device": str(DEVICE),
        "classes": train_dataset.classes,
        "train_images": len(train_dataset),
        "validation_images": len(val_dataset),
        "test_images": len(test_dataset),
        "best_validation_accuracy":
            best_val_accuracy,
        "test_results":
            test_results,
        "history":
            history,
        "training_time_seconds":
            time.time() - start_time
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