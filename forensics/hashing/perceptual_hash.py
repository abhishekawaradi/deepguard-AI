"""Perceptual hashing (dHash / aHash) for cross-case visual similarity matching."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image


def _bits_to_hex(bits: np.ndarray) -> str:
    flat = [1 if bool(value) else 0 for value in bits.flatten()]
    value = 0
    for bit in flat:
        value = (value << 1) | bit
    width = len(flat) // 4
    return f"{value:0{width}x}"


def compute_dhash(image_path: str | Path, hash_size: int = 8) -> str:
    """Compute a 64-bit difference hash invariant to mild resizing and recompression."""
    with Image.open(Path(image_path)) as img:
        gray = img.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
        pixels = np.asarray(gray, dtype=np.int16)
    diff = pixels[:, 1:] > pixels[:, :-1]
    return _bits_to_hex(diff)


def compute_ahash(image_path: str | Path, hash_size: int = 8) -> str:
    """Compute a 64-bit average luminance hash."""
    with Image.open(Path(image_path)) as img:
        gray = img.convert("L").resize((hash_size, hash_size), Image.Resampling.LANCZOS)
        pixels = np.asarray(gray, dtype=np.float32)
    mean_val = float(pixels.mean())
    return _bits_to_hex(pixels >= mean_val)


def compute_perceptual_hashes(image_path: str | Path) -> dict[str, Any]:
    """Return both dHash and aHash digests for an image file."""
    path = Path(image_path)
    if not path.is_file():
        return {"status": "FILE_NOT_FOUND", "dhash": None, "ahash": None}
    try:
        return {
            "status": "HASH_COMPUTED",
            "dhash": compute_dhash(path),
            "ahash": compute_ahash(path),
            "bit_length": 64,
        }
    except Exception as exc:
        return {"status": "HASH_FAILED", "dhash": None, "ahash": None, "error": str(exc)}


def hamming_distance(hex_a: str, hex_b: str) -> int:
    """Compute Hamming distance between two equal-length hex perceptual hashes."""
    if not hex_a or not hex_b or len(hex_a) != len(hex_b):
        return 64
    xor_val = int(hex_a, 16) ^ int(hex_b, 16)
    return xor_val.bit_count()


def similarity_score(hex_a: str, hex_b: str) -> float:
    """Return normalized [0.0, 1.0] perceptual similarity."""
    total_bits = max(1, len(hex_a) * 4)
    dist = hamming_distance(hex_a, hex_b)
    return round(max(0.0, 1.0 - (dist / total_bits)), 4)
