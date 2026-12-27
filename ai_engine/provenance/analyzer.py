from pathlib import Path

from .hashing import calculate_sha256
from .metadata import extract_image_metadata
from .risk_engine import assess_provenance_risk
from forensics.provenance.c2pa_verifier import verify_content_credentials


def analyze_provenance(file_path: str | Path) -> dict:
    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")

    sha256 = calculate_sha256(path)
    metadata = extract_image_metadata(path)
    risk = assess_provenance_risk(metadata)

    return {
        "status": "PROVENANCE_ANALYSIS_COMPLETED",
        "file": {
            "filename": path.name,
            "sha256": sha256,
            "size_bytes": path.stat().st_size,
        },
        "metadata": metadata,
        "provenance_assessment": risk,
        "content_credentials": verify_content_credentials(path),
    }
