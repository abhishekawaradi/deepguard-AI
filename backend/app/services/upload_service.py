"""Bounded, streaming upload persistence helpers."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import BinaryIO


class UploadTooLargeError(ValueError):
    """Raised when a streamed upload exceeds its configured byte ceiling."""


class EmptyUploadError(ValueError):
    """Raised when the uploaded file contains no bytes."""


def stream_upload_to_path(
    source: BinaryIO,
    destination: str | Path,
    *,
    max_bytes: int,
    chunk_size: int = 1024 * 1024,
) -> tuple[int, str]:
    """Copy a spooled upload to a private intake file without buffering it all.

    The destination is removed on every failure, including a size-limit hit.
    Returns the byte count and SHA-256 of the exact bytes written.
    """
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    digest = hashlib.sha256()
    try:
        with target.open("xb") as output:
            while True:
                chunk = source.read(chunk_size)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise UploadTooLargeError(
                        f"Uploaded file exceeds the {max_bytes}-byte limit."
                    )
                output.write(chunk)
                digest.update(chunk)
        if total == 0:
            raise EmptyUploadError("Uploaded file is empty.")
        return total, digest.hexdigest()
    except Exception:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        raise
