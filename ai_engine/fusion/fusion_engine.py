"""Cross-modal correlation without combining uncalibrated scores."""

from __future__ import annotations

from typing import Any


FUSION_VERSION = "3.0"
SUPPORTED_MODALITIES = ("IMAGE", "VIDEO", "AUDIO", "URL", "APK", "TEXT", "PROVENANCE")


def _as_record(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _native_model_output(source: dict[str, Any]) -> dict[str, Any]:
    """Return source scores unchanged, clearly labeled as model outputs."""
    classification = {}
    for key in ("deepfake_classification", "ai_classification", "classification", "risk_assessment", "provenance_assessment"):
        if isinstance(source.get(key), dict):
            classification = source[key]
            break
    return {
        "prediction": source.get("prediction") or classification.get("prediction"),
        "risk_score": source.get("risk_score", classification.get("risk_score")),
        "risk_level": source.get("risk_level") or classification.get("risk_level"),
        "fake_probability": classification.get("fake_probability"),
        "real_probability": classification.get("real_probability"),
        "calibration_status": "INSUFFICIENT_DATA",
    }


def _indicator_values(source: dict[str, Any], effect: str) -> list[str]:
    normalized = _as_record(source.get("forensic_result") or source.get("normalized"))
    containers = [normalized, source]
    values: list[str] = []
    for container in containers:
        keys = {
            "SUPPORTING": ("supporting_indicators",),
            "CONTRADICTING": ("contradicting_indicators",),
            "NON_DIAGNOSTIC": ("non_diagnostic_indicators",),
        }[effect]
        for key in keys:
            entries = container.get(key)
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if isinstance(entry, str):
                    text = entry.strip()
                elif isinstance(entry, dict):
                    declared_effect = str(entry.get("effect", effect)).upper()
                    if declared_effect != effect:
                        continue
                    text = str(entry.get("observation") or entry.get("description") or entry.get("indicator") or "").strip()
                else:
                    continue
                if text and text not in values:
                    values.append(text)
        findings = container.get("findings")
        if isinstance(findings, list):
            for finding in findings:
                if not isinstance(finding, dict) or str(finding.get("effect", "")).upper() != effect:
                    continue
                text = str(finding.get("observation") or finding.get("description") or "").strip()
                if text and text not in values:
                    values.append(text)
    return values


def _correlate(indicators: dict[str, dict[str, list[str]]]) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for modality, groups in indicators.items():
        for effect, observations in groups.items():
            for observation in observations:
                key = " ".join(observation.casefold().split())
                if not key:
                    continue
                item = grouped.setdefault(key, {"observation": observation, "modalities": set(), "effects": set()})
                item["modalities"].add(modality)
                item["effects"].add(effect)
    correlations = []
    for item in grouped.values():
        if len(item["modalities"]) < 2:
            continue
        effects = sorted(item["effects"])
        correlations.append({
            "observation": item["observation"],
            "modalities": sorted(item["modalities"]),
            "effects_reported": effects,
            "correlation_type": "CONFLICTING_LABELS" if len(effects) > 1 else effects[0],
            "basis": "Exact normalized observation text reported by multiple modalities; this is a record-level correlation, not proof of a common cause.",
        })
    return correlations


def fuse_results(
    *,
    image: dict[str, Any] | None = None,
    video: dict[str, Any] | None = None,
    audio: dict[str, Any] | None = None,
    url: dict[str, Any] | None = None,
    apk: dict[str, Any] | None = None,
    text: dict[str, Any] | None = None,
    provenance: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Correlate explicit observations while preserving every modality output.

    Model scores and probabilities are never averaged or converted into a joint
    suspicion score. Low scores are not treated as evidence of authenticity.
    """
    inputs = dict(zip(SUPPORTED_MODALITIES, (image, video, audio, url, apk, text, provenance)))
    modality_results: list[dict[str, Any]] = []
    indicator_map: dict[str, dict[str, list[str]]] = {}

    for modality, value in inputs.items():
        if value is None:
            continue
        source = _as_record(value)
        normalized = _as_record(source.get("forensic_result") or source.get("normalized"))
        indicators = {
            "SUPPORTING": _indicator_values(source, "SUPPORTING"),
            "CONTRADICTING": _indicator_values(source, "CONTRADICTING"),
            "NON_DIAGNOSTIC": _indicator_values(source, "NON_DIAGNOSTIC"),
        }
        indicator_map[modality] = indicators
        modality_results.append({
            "modality": modality,
            "available": True,
            "source_status": source.get("status") or source.get("analysis_status"),
            "source_prediction": source.get("prediction") or normalized.get("classification", {}).get("label"),
            "model_output": _native_model_output(source),
            "supporting_indicators": indicators["SUPPORTING"],
            "contradicting_indicators": indicators["CONTRADICTING"],
            "non_diagnostic_indicators": indicators["NON_DIAGNOSTIC"],
            "evidence_id": source.get("evidence_id") or normalized.get("evidence_id"),
            "sha256": source.get("sha256"),
        })

    correlations = _correlate(indicator_map)
    supporting_correlations = sum("SUPPORTING" in row["effects_reported"] for row in correlations)
    contradicting_correlations = sum("CONTRADICTING" in row["effects_reported"] for row in correlations)
    if not modality_results:
        assessment = "INSUFFICIENT_DATA"
    elif len(modality_results) == 1:
        assessment = "SINGLE_MODALITY_ONLY"
    elif supporting_correlations and contradicting_correlations:
        assessment = "MIXED_CORRELATED_INDICATORS"
    elif supporting_correlations:
        assessment = "CORRELATED_SUPPORTING_INDICATORS"
    elif contradicting_correlations:
        assessment = "CORRELATED_CONTRADICTING_INDICATORS"
    else:
        assessment = "NO_CROSS_MODAL_CORRELATION_IDENTIFIED"

    count = len(modality_results)
    coverage = round(100 * count / len(SUPPORTED_MODALITIES), 2)
    return {
        "status": "FUSION_COMPLETED" if modality_results else "FUSION_FAILED",
        "fusion_version": FUSION_VERSION,
        "modalities_used": [row["modality"] for row in modality_results],
        "modality_count": count,
        "supported_modality_count": len(SUPPORTED_MODALITIES),
        "coverage_percent": coverage,
        "combined_suspicion_score": None,
        "calibration_status": "INSUFFICIENT_DATA",
        "calibrated_probability": None,
        "probability_applicable": True,
        "overall_assessment": assessment,
        "investigation_verdict": "CORRELATION_SUMMARY_ONLY",
        "modality_results": modality_results,
        "cross_modal_correlations": correlations,
        "supporting_correlation_count": supporting_correlations,
        "contradicting_correlation_count": contradicting_correlations,
        "fusion_method": "Exact-text categorical correlation of explicitly reported indicators; source model scores remain separate and are not averaged.",
        "explanation": {
            "summary": assessment.replace("_", " ").title(),
            "primary_evidence": correlations,
            "caution": "A lack of correlation is not evidence of authenticity. Correlation does not establish a shared cause or prove manipulation, fraud, or intent.",
        },
        "calibrated": False,
        "limitations": [
            "No joint suspicion probability or combined score is calculated.",
            "Per-modality scores are preserved as backend model outputs and may be uncalibrated.",
            "Only explicitly categorized supporting, contradicting, and non-diagnostic indicators are correlated.",
            "Exact text matching can miss semantically equivalent observations and can match coincidental wording.",
            "Missing modalities are not treated as low-risk or authentic evidence.",
            "This correlation summary is an investigative aid, not a forensic conclusion.",
        ],
    }
