"""Best-effort source-video split leakage checks for known frame filenames."""

from __future__ import annotations

import re
from pathlib import Path
from collections.abc import Iterable, Mapping


_REAL_FRAME = re.compile(r"^real_(\d+)_frame_", re.IGNORECASE)
_FAKE_FRAME = re.compile(r"^fake_(\d+)_(\d+)_frame_", re.IGNORECASE)


def source_video_ids(filename: str | Path) -> set[str]:
    """Extract known FaceForensics-style source/target IDs from a frame name."""
    stem = Path(filename).stem
    fake_match = _FAKE_FRAME.match(stem)
    if fake_match:
        return {fake_match.group(1), fake_match.group(2)}
    real_match = _REAL_FRAME.match(stem)
    if real_match:
        return {real_match.group(1)}
    return set()


def find_cross_split_source_overlap(
    samples_by_split: Mapping[str, Iterable[str | Path]],
) -> dict[str, tuple[str, ...]]:
    """Return recognized source-video IDs found in more than one split."""
    splits_by_id: dict[str, set[str]] = {}
    for split_name, filenames in samples_by_split.items():
        for filename in filenames:
            for video_id in source_video_ids(filename):
                splits_by_id.setdefault(video_id, set()).add(split_name)
    return {
        video_id: tuple(sorted(split_names))
        for video_id, split_names in sorted(splits_by_id.items())
        if len(split_names) > 1
    }
