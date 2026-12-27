from __future__ import annotations

import hashlib
import json
import math
import re
import zipfile
from pathlib import Path
from typing import Any

from androguard.core.apk import APK

from ai_engine.apk.certificate_analyzer import analyze_certificate
from ai_engine.apk.dex_analyzer import analyze_dex
from ai_engine.apk.manifest_analyzer import analyze_manifest
from ai_engine.apk.permission_analyzer import analyze_permissions
from ai_engine.apk.risk_engine import calculate_apk_risk
from ai_engine.apk.string_analyzer import analyze_strings


APK_MAGIC = b"PK"
MAX_APK_SIZE = 300 * 1024 * 1024

SUSPICIOUS_FILE_EXTENSIONS = {
    ".dex",
    ".so",
    ".jar",
    ".aar",
    ".sh",
    ".js",
    ".html",
    ".htm",
    ".bin",
    ".dat",
}

URL_PATTERN = re.compile(
    rb"https?://[^\x00-\x20\"'<>]{4,500}",
    re.IGNORECASE,
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def _entropy(data: bytes) -> float:
    if not data:
        return 0.0

    frequencies = [0] * 256

    for byte in data:
        frequencies[byte] += 1

    length = len(data)
    entropy = 0.0

    for frequency in frequencies:
        if frequency:
            probability = frequency / length
            entropy -= probability * math.log2(probability)

    return round(entropy, 4)


def _zip_structure(path: Path) -> dict[str, Any]:
    files: list[str] = []
    suspicious_files: list[str] = []
    dex_files: list[str] = []
    native_libraries: list[str] = []
    urls: set[str] = set()
    total_uncompressed = 0

    with zipfile.ZipFile(path, "r") as archive:
        for info in archive.infolist():
            name = info.filename
            files.append(name)
            total_uncompressed += info.file_size

            suffix = Path(name).suffix.lower()

            if suffix in SUSPICIOUS_FILE_EXTENSIONS:
                suspicious_files.append(name)

            if name.endswith(".dex"):
                dex_files.append(name)

            if name.endswith(".so"):
                native_libraries.append(name)

            try:
                if not info.is_dir():
                    with archive.open(info) as member:
                        sample = member.read(5 * 1024 * 1024)

                    for match in URL_PATTERN.findall(sample):
                        try:
                            urls.add(match.decode("utf-8", errors="ignore"))
                        except Exception:
                            pass
            except Exception:
                continue

    return {
        "file_count": len(files),
        "files": files,
        "suspicious_files": suspicious_files,
        "dex_files": dex_files,
        "native_libraries": native_libraries,
        "embedded_urls": sorted(urls),
        "total_uncompressed_size": total_uncompressed,
    }


def _validate_apk(path: Path) -> None:
    if not path.exists():
        raise FileNotFoundError(f"APK file does not exist: {path}")

    if not path.is_file():
        raise ValueError("APK path is not a regular file.")

    if path.suffix.lower() != ".apk":
        raise ValueError("Uploaded file must have an .apk extension.")

    size = path.stat().st_size

    if size == 0:
        raise ValueError("APK file is empty.")

    if size > MAX_APK_SIZE:
        raise ValueError("APK exceeds the 300 MB maximum analysis size.")

    with path.open("rb") as handle:
        magic = handle.read(2)

    if magic != APK_MAGIC:
        raise ValueError("File does not have a valid ZIP/APK signature.")

    try:
        with zipfile.ZipFile(path, "r") as archive:
            if archive.testzip() is not None:
                raise ValueError("APK ZIP structure is corrupted.")
    except zipfile.BadZipFile as exc:
        raise ValueError("Uploaded file is not a valid APK/ZIP archive.") from exc


def analyze_apk(apk_path: str | Path) -> dict[str, Any]:
    """
    Perform static forensic analysis of an Android APK.

    The APK is never installed, launched, or executed.
    """

    path = Path(apk_path)

    _validate_apk(path)

    sha256 = _sha256(path)
    file_size = path.stat().st_size

    try:
        apk = APK(str(path))
    except Exception as exc:
        raise ValueError(f"Unable to parse Android APK: {exc}") from exc

    package_name = apk.get_package()
    app_name = apk.get_app_name()
    version_name = apk.get_androidversion_name()
    version_code = apk.get_androidversion_code()
    min_sdk = apk.get_min_sdk_version()
    target_sdk = apk.get_target_sdk_version()

    structure = _zip_structure(path)

    manifest = analyze_manifest(apk)
    permissions = analyze_permissions(apk, manifest)
    strings = analyze_strings(path, structure)
    dex = analyze_dex(path, structure)
    certificate = analyze_certificate(apk)

    metadata = {
        "filename": path.name,
        "size_bytes": file_size,
        "sha256": sha256,
        "package_name": package_name,
        "app_name": app_name,
        "version_name": version_name,
        "version_code": version_code,
        "min_sdk": min_sdk,
        "target_sdk": target_sdk,
    }

    risk = calculate_apk_risk(
        metadata=metadata,
        structure=structure,
        manifest=manifest,
        permissions=permissions,
        strings=strings,
        dex=dex,
        certificate=certificate,
    )

    return {
        "status": "APK_ANALYSIS_COMPLETED",
        "analysis_type": "APK",
        "metadata": metadata,
        "structure": structure,
        "manifest": manifest,
        "permissions": permissions,
        "strings": strings,
        "dex": dex,
        "certificate": certificate,
        "risk": risk,
    }


def save_apk_report(report: dict[str, Any], output_path: str | Path) -> None:
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)

    with output.open("w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, default=str)
