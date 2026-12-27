"""Local scam taxonomy and MITRE ATT&CK / fraud pattern database."""

from __future__ import annotations

import re
from typing import Any


SCAM_TAXONOMIES: tuple[dict[str, Any], ...] = (
    {
        "id": "SCAM-UPI-COLLECT",
        "title": "UPI / Payment Refund & Collect Fraud",
        "mitre_attack": "T1566.002",
        "severity": "HIGH",
        "patterns": (
            r"\bupi\b", r"\bpaytm\b", r"\bphonepe\b", r"\bgpay\b",
            r"\bcollect\s+request\b", r"\benter\s+pin\b", r"\brefund\b", r"\bcashback\b",
        ),
        "guidance": "Verify payee VPA independently; receiving money on UPI never requires entering a UPI PIN.",
    },
    {
        "id": "SCAM-KYC-SUSPENSION",
        "title": "Fake KYC / Account Suspension Urgency Lure",
        "mitre_attack": "T1656",
        "severity": "HIGH",
        "patterns": (
            r"\bkyc\b", r"\bsuspended\b", r"\bblocked\b", r"\bdeactivate\b",
            r"\bverify\s+immediately\b", r"\baccount\s+update\b", r"\bpan\s+card\b",
        ),
        "guidance": "Do not open embedded links; verify account status directly through the institution's official app.",
    },
    {
        "id": "SCAM-OTP-CREDENTIAL",
        "title": "OTP / Credential Harvesting",
        "mitre_attack": "T1056",
        "severity": "CRITICAL",
        "patterns": (
            r"\botp\b", r"\bone[-\s]?time\s+password\b", r"\bcvv\b",
            r"\bpin\b", r"\breset\s+password\b", r"\bverification\s+code\b",
        ),
        "guidance": "Never share one-time codes or credentials; rotate compromised credentials immediately.",
    },
    {
        "id": "SCAM-CRYPTO-DRAIN",
        "title": "Crypto Wallet / Airdrop Drain Lure",
        "mitre_attack": "T1204",
        "severity": "HIGH",
        "patterns": (
            r"\bairdrop\b", r"\bseed\s+phrase\b", r"\bmnemonic\b",
            r"\bwallet\s+connect\b", r"\busdt\b", r"\bclaim\s+reward\b",
        ),
        "guidance": "Inspect smart-contract approvals and never enter seed phrases on external sites.",
    },
    {
        "id": "SCAM-COURIER-IMPERSONATION",
        "title": "Parcel / Customs / Authority Impersonation",
        "mitre_attack": "T1566.003",
        "severity": "MEDIUM",
        "patterns": (
            r"\bcustoms\b", r"\bparcel\b", r"\bdelivery\s+failed\b",
            r"\bpolice\b", r"\barrest\s+warrant\b", r"\bdigital\s+arrest\b",
        ),
        "guidance": "Confirm courier tracking or official notices via verified government/carrier portals.",
    },
)


def match_scam_taxonomies(text: str) -> list[dict[str, Any]]:
    """Match input text against structured offline scam & MITRE ATT&CK patterns."""
    content = (text or "").strip()
    if not content:
        return []
    matches: list[dict[str, Any]] = []
    for entry in SCAM_TAXONOMIES:
        hits = []
        for pattern in entry["patterns"]:
            found = re.findall(pattern, content, flags=re.IGNORECASE)
            if found:
                hits.append(str(found[0]))
        if hits:
            matches.append({
                "taxonomy_id": entry["id"],
                "title": entry["title"],
                "mitre_attack": entry["mitre_attack"],
                "severity": entry["severity"],
                "matched_terms": sorted(set(term.lower() for term in hits)),
                "guidance": entry["guidance"],
            })
    return matches
