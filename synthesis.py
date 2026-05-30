from __future__ import annotations

from typing import Any, List

from findings import findings_from_state
from ocfix_types import FixCandidate, Finding, OCFixState, RootCauseCandidate, SynthesisResult


def finding_id(finding: Finding) -> str:
    return str(finding.get("id") or "")


def finding_evidence_refs(finding: Finding) -> List[str]:
    refs = finding.get("evidence_refs", [])
    if not isinstance(refs, list):
        return []
    return [str(ref) for ref in refs if ref]


def unique_strings(values: List[str]) -> List[str]:
    seen: set[str] = set()
    result: List[str] = []
    for value in values:
        if not value or value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def score_finding(finding: Finding) -> float:
    try:
        confidence = float(finding.get("confidence", 0.5))
    except (TypeError, ValueError):
        confidence = 0.5

    validation = finding.get("local_validation")
    source_type = finding.get("source_type")
    if validation == "confirmed":
        confidence += 0.18
    elif validation == "contradicted":
        confidence += 0.08
    elif validation == "not_checked":
        confidence -= 0.18

    if source_type == "local":
        confidence += 0.12
    elif source_type == "rule":
        confidence += 0.10
    elif source_type in {"web", "rag"}:
        confidence -= 0.04

    return max(0.0, min(1.0, confidence))


def fix_candidate_from_mismatch(index: int, finding: Finding) -> FixCandidate:
    refs = finding_evidence_refs(finding)
    source_id = finding_id(finding)
    return {
        "id": f"fix-{index:03d}",
        "title": "Lokalen Config-Mismatch beheben",
        "summary": str(finding.get("claim") or "Lokale Konfiguration passt nicht zu einem validierten Finding."),
        "source_finding_ids": [source_id] if source_id else [],
        "evidence_ids": refs,
        "preconditions": [
            "Die betroffene Config wurde durch eine lokale Probe geprüft.",
            "Der vorgeschlagene Config-Key stammt aus einem Upstream-, Regel- oder RAG-Finding.",
        ],
        "risk_level": str(finding.get("risk_level") or "medium"),
        "requires_approval": True,
        "action_type": "config-review",
        "local_validation": "confirmed",
        "verification": [
            "Die passende lokale Config-Probe erneut ausführen.",
            "Die ursprüngliche Fehlersignatur in Logs/Sessions erneut prüfen.",
        ],
    }


def root_cause_from_mismatch(index: int, finding: Finding) -> RootCauseCandidate:
    source_id = finding_id(finding)
    return {
        "id": f"cause-{index:03d}",
        "title": "Lokaler Config-Mismatch",
        "summary": str(finding.get("claim") or "Lokale Konfiguration widerspricht einem validierten Finding."),
        "confidence": score_finding(finding),
        "source_finding_ids": [source_id] if source_id else [],
        "evidence_ids": finding_evidence_refs(finding),
        "local_validation": "confirmed",
        "risk_level": str(finding.get("risk_level") or "medium"),
    }


def root_cause_from_confirmed_finding(index: int, finding: Finding) -> RootCauseCandidate:
    source_id = finding_id(finding)
    return {
        "id": f"cause-{index:03d}",
        "title": str(finding.get("claim_type") or "Validiertes Finding"),
        "summary": str(finding.get("claim") or "Ein Finding wurde lokal bestätigt."),
        "confidence": score_finding(finding),
        "source_finding_ids": [source_id] if source_id else [],
        "evidence_ids": finding_evidence_refs(finding),
        "local_validation": "confirmed",
        "risk_level": str(finding.get("risk_level") or "low"),
    }


def missing_evidence_from_findings(findings: List[Finding]) -> List[str]:
    missing: List[str] = []
    for finding in findings:
        if finding.get("local_validation") != "not_checked":
            continue
        probes = finding.get("recommended_next_probe_names", [])
        if isinstance(probes, list) and probes:
            missing.extend(f"{probe} probe has not run for finding {finding.get('id')}" for probe in probes)
        else:
            missing.append(f"local validation missing for finding {finding.get('id')}")
    return unique_strings(missing)


def diagnostic_hypotheses_from_findings(findings: List[Finding]) -> List[dict[str, Any]]:
    hypotheses: List[dict[str, Any]] = []
    for finding in sorted(findings, key=score_finding, reverse=True)[:5]:
        claim = str(finding.get("claim") or "")
        if not claim:
            continue
        hypotheses.append(
            {
                "title": str(finding.get("claim_type") or "finding"),
                "confidence": score_finding(finding),
                "evidence_for": [claim],
                "evidence_against": []
                if finding.get("local_validation") in {"confirmed", "not_applicable"}
                else [f"local_validation={finding.get('local_validation')}"],
                "next_probe_names": finding.get("recommended_next_probe_names", []),
            }
        )
    return hypotheses


def synthesize_findings(state: OCFixState) -> OCFixState:
    facts = dict(state.get("facts", {}) or {})
    findings = findings_from_state(state)

    confirmed_mismatches = [
        finding
        for finding in findings
        if finding.get("claim_type") == "local_mismatch" and finding.get("local_validation") == "confirmed"
    ]
    confirmed_non_mismatches = [
        finding
        for finding in findings
        if finding.get("local_validation") == "confirmed" and finding.get("claim_type") != "local_mismatch"
    ]

    root_causes: List[RootCauseCandidate] = []
    fix_candidates: List[FixCandidate] = []

    for finding in sorted(confirmed_mismatches, key=score_finding, reverse=True):
        root_causes.append(root_cause_from_mismatch(len(root_causes) + 1, finding))
        fix_candidates.append(fix_candidate_from_mismatch(len(fix_candidates) + 1, finding))

    if not root_causes:
        for finding in sorted(confirmed_non_mismatches, key=score_finding, reverse=True)[:3]:
            root_causes.append(root_cause_from_confirmed_finding(len(root_causes) + 1, finding))

    missing_evidence = missing_evidence_from_findings(findings)
    if root_causes:
        confidence = max(float(candidate.get("confidence", 0.0)) for candidate in root_causes)
    elif findings:
        confidence = min(0.55, max(score_finding(finding) for finding in findings))
    else:
        confidence = 0.15

    synthesis: SynthesisResult = {
        "schema_version": "ocfix.synthesis.v1",
        "diagnostic_hypotheses": diagnostic_hypotheses_from_findings(findings),
        "root_cause_candidates": root_causes,
        "fix_candidates": fix_candidates,
        "missing_evidence": missing_evidence,
        "confidence": round(confidence, 2),
    }

    facts["synthesis"] = synthesis
    facts["fix_candidates"] = fix_candidates
    return {**state, "facts": facts}
