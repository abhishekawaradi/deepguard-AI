from pathlib import Path
import json

from datasets import load_dataset
import soundfile as sf


PROJECT_ROOT = Path(__file__).resolve().parents[2]

REAL_DIR = PROJECT_ROOT / "datasets" / "audio" / "real"
FAKE_DIR = PROJECT_ROOT / "datasets" / "audio" / "fake"

REAL_DIR.mkdir(parents=True, exist_ok=True)
FAKE_DIR.mkdir(parents=True, exist_ok=True)

TARGET_PER_CLASS = 100


def main():
    print("Loading ASVspoof 2021 DF metadata...")
    
    dataset = load_dataset(
        "SpeechAntiSpoofingBenchmarks/ASVspoof2021_DF",
        split="test",
        streaming=True,
    )

    real_count = 0
    fake_count = 0

    metadata = []

    for item in dataset:
        label = item["label"]
        notes = json.loads(item["notes"])

        if label == 0 and real_count < TARGET_PER_CLASS:
            output_dir = REAL_DIR
            class_name = "real"
            index = real_count
            real_count += 1

        elif label == 1 and fake_count < TARGET_PER_CLASS:
            output_dir = FAKE_DIR
            class_name = "fake"
            index = fake_count
            fake_count += 1

        else:
            continue

        audio = item["audio"]

        output_path = output_dir / f"{class_name}_{index:04d}.wav"

        sf.write(
            output_path,
            audio["array"],
            audio["sampling_rate"],
        )

        metadata.append(
            {
                "filename": output_path.name,
                "class": class_name,
                "label": int(label),
                "speaker_id": notes.get("speaker_id"),
                "attack_id": notes.get("attack_id"),
                "vocoder": notes.get("vocoder"),
                "source": notes.get("source"),
                "subset": notes.get("subset"),
            }
        )

        print(
            f"Saved {class_name}: "
            f"{real_count}/{TARGET_PER_CLASS} real, "
            f"{fake_count}/{TARGET_PER_CLASS} fake"
        )

        if (
            real_count >= TARGET_PER_CLASS
            and fake_count >= TARGET_PER_CLASS
        ):
            break

    metadata_path = PROJECT_ROOT / "datasets" / "audio" / "metadata.json"

    with open(metadata_path, "w", encoding="utf-8") as file:
        json.dump(metadata, file, indent=2)

    print()
    print("DATASET PREPARATION COMPLETED")
    print(f"Real samples: {real_count}")
    print(f"Fake samples: {fake_count}")
    print(f"Metadata: {metadata_path}")


if __name__ == "__main__":
    main()