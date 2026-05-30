from __future__ import annotations

import re
from typing import Any, List

from ocfix_types import (
    Finding,
    FindingClaimType,
    FindingLocalValidation,
    FindingSourceType,
    FixPlanRisk,
    OCFixState,
)

VALID_SOURCE_TYPES: set[FindingSourceType] = {"local", "rule", "rag", "web", "synthesis"}
VALID_CLAIM_TYPES: set[FindingClaimType] = {
    "config_key",
    "known_issue",
    "fixed_upstream",
    "workaround",
    "version_signal",
    "local_mismatch",
    "missing_local_evidence",
    "unknown",
}
VALID_LOCAL_VALIDATION: set[FindingLocalValidation] = {
    "confirmed",
    "contradicted",
    "not_checked",
    "not_applicable",
}
VALID_RISKS: set[FixPlanRisk] = {"low", "medium", "high"}


def findings_from_state(state: OCFixState) -> List[Finding]:
    facts = state.get("facts", {}) or {}
    findings = facts.get("findings", [])
    if not isinstance(findings, list):
        return []
    return [finding for finding in findings if isinstance(finding, dict)]


def next_finding_id(findings: List[Finding]) -> str:
    max_seen = 0
    for finding in findings:
        raw = str(finding.get("id", ""))
        match = re.fullmatch(r"fnd-(\d+)", raw)
        if match:
            max_seen = max(max_seen, int(match.group(1)))
    return f"fnd-{max_seen + 1:03d}"


def normalize_finding(finding: Finding, *, finding_id: str) -> Finding:
    source_type = str(finding.get("source_type") or "synthesis")
    claim_type = str(finding.get("claim_type") or "unknown")
    local_validation = str(finding.get("local_validation") or "not_checked")
    risk = str(finding.get("risk_level") or "low")

    try:
        confidence = float(finding.get("confidence", 0.5))
    except (TypeError, ValueError):
        confidence = 0.5
    confidence = max(0.0, min(1.0, confidence))

    evidence_refs = finding.get("evidence_refs", [])
    if not isinstance(evidence_refs, list):
        evidence_refs = []

    next_probes = finding.get("recommended_next_probe_names", [])
    if not isinstance(next_probes, list):
        next_probes = []

    return {
        "id": str(finding.get("id") or finding_id),
        "source_type": source_type if source_type in VALID_SOURCE_TYPES else "synthesis",
        "source_name": str(finding.get("source_name") or ""),
        "claim_type": claim_type if claim_type in VALID_CLAIM_TYPES else "unknown",
        "claim": str(finding.get("claim") or ""),
        "confidence": confidence,
        "evidence_refs": [str(ref) for ref in evidence_refs if ref],
        "local_validation": local_validation if local_validation in VALID_LOCAL_VALIDATION else "not_checked",
        "risk_level": risk if risk in VALID_RISKS else "low",
        "recommended_next_probe_names": [str(name) for name in next_probes if name],
    }


def add_finding(state: OCFixState, finding: Finding) -> OCFixState:
    facts = dict(state.get("facts", {}) or {})
    findings = list(findings_from_state(state))
    findings.append(normalize_finding(finding, finding_id=next_finding_id(findings)))
    facts["findings"] = findings
    return {**state, "facts": facts}


def findings_by_type(state: OCFixState, claim_type: str) -> List[Finding]:
    return [finding for finding in findings_from_state(state) if finding.get("claim_type") == claim_type]


def finding_ids_for_source(state: OCFixState, source_name: str) -> List[str]:
    return [
        str(finding.get("id"))
        for finding in findings_from_state(state)
        if finding.get("source_name") == source_name and finding.get("id")
    ]


def compact_findings(state_or_findings: OCFixState | List[Finding]) -> List[dict[str, Any]]:
    findings = state_or_findings if isinstance(state_or_findings, list) else findings_from_state(state_or_findings)
    return [
        {
            "id": finding.get("id"),
            "source_type": finding.get("source_type"),
            "source_name": finding.get("source_name"),
            "claim_type": finding.get("claim_type"),
            "claim": finding.get("claim"),
            "confidence": finding.get("confidence"),
            "evidence_refs": finding.get("evidence_refs", []),
            "local_validation": finding.get("local_validation"),
            "risk_level": finding.get("risk_level"),
            "recommended_next_probe_names": finding.get("recommended_next_probe_names", []),
        }
        for finding in findings
        if isinstance(finding, dict)
    ]
