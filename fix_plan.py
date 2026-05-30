from __future__ import annotations

from typing import Any, List

from ocfix_types import FixCandidate, FixPlan, FixPlanRisk, FixPlanStep, OCFixState, RuleMatch
from state import infer_npm_package

RISK_ORDER: dict[FixPlanRisk, int] = {
    "low": 0,
    "medium": 1,
    "high": 2,
}


def normalize_risk(value: Any) -> FixPlanRisk:
    raw = str(value or "medium").strip().lower()
    if raw in {"critical", "high"}:
        return "high"
    if raw in {"normal", "medium"}:
        return "medium"
    if raw == "low":
        return "low"
    return "medium"


def max_risk(risks: List[FixPlanRisk]) -> FixPlanRisk:
    if not risks:
        return "medium"
    return max(risks, key=lambda risk: RISK_ORDER[risk])


def matched_rules_from_state(state: OCFixState) -> List[RuleMatch]:
    facts = state.get("facts", {}) or {}
    rules = facts.get("matched_rules", [])
    if isinstance(rules, list) and rules:
        return [rule for rule in rules if isinstance(rule, dict)]

    for observation in reversed(state.get("observations", []) or []):
        if not isinstance(observation, dict) or observation.get("name") != "rules":
            continue
        observed_rules = observation.get("matched_rules", [])
        if isinstance(observed_rules, list):
            return [rule for rule in observed_rules if isinstance(rule, dict)]

    return []


def fix_candidates_from_state(state: OCFixState) -> List[FixCandidate]:
    facts = state.get("facts", {}) or {}
    candidates = facts.get("fix_candidates", [])
    if not isinstance(candidates, list) or not candidates:
        synthesis = facts.get("synthesis", {})
        if isinstance(synthesis, dict):
            candidates = synthesis.get("fix_candidates", [])
    if not isinstance(candidates, list):
        return []
    return [candidate for candidate in candidates if isinstance(candidate, dict)]


def text_for_plan_context(state: OCFixState, rules: List[RuleMatch]) -> str:
    parts: List[str] = [str(state.get("user_problem", ""))]
    signature = state.get("signature", {})
    if isinstance(signature, dict):
        for key in ("summary", "error_terms", "search_terms", "likely_domains"):
            parts.append(str(signature.get(key, "")))
    for rule in rules:
        parts.extend(
            [
                str(rule.get("id", "")),
                str(rule.get("category", "")),
                str(rule.get("recommended_fix", {}).get("type", ""))
                if isinstance(rule.get("recommended_fix"), dict)
                else "",
            ]
        )
    return "\n".join(parts).lower()


def is_media_image_context(state: OCFixState, rules: List[RuleMatch]) -> bool:
    text = text_for_plan_context(state, rules)
    return any(
        term in text
        for term in [
            "media-understanding",
            "image description timed out",
            "prompt:images",
            "openclaw-media",
            "tools.media.image",
            "media image",
        ]
    )


def is_npm_context(state: OCFixState, rules: List[RuleMatch]) -> bool:
    text = text_for_plan_context(state, rules)
    return any(
        term in text
        for term in [
            "cannot find package",
            "cannot find module",
            "err_module_not_found",
            "npm-resolution",
            "node-module",
            "npm-global",
        ]
    )


def step_from_rule(rule: RuleMatch, index: int, package: str | None) -> FixPlanStep:
    recommended_fix = rule.get("recommended_fix", {})
    if not isinstance(recommended_fix, dict):
        recommended_fix = {}

    rule_id = str(rule.get("id") or f"rule-{index + 1}")
    fix_type = str(recommended_fix.get("type") or "manual-review")
    fix_package = str(recommended_fix.get("package") or package or "")
    risk = normalize_risk(recommended_fix.get("risk") or rule.get("risk") or rule.get("priority"))
    summary = str(recommended_fix.get("summary") or rule.get("title") or "Manual review required")

    commands = recommended_fix.get("commands", [])
    if not isinstance(commands, list):
        commands = []

    return {
        "id": f"rule-{index + 1}-{rule_id}",
        "title": str(rule.get("title") or rule_id),
        "source": "matched_rule",
        "source_rule_id": rule_id,
        "action_type": fix_type,
        "summary": summary,
        "package": fix_package,
        "risk_level": risk,
        "requires_approval": risk != "low",
        "status": "proposed",
        "evidence": [
            f"Matched rule: {rule_id}",
            f"Category: {rule.get('category', 'unknown')}",
            f"Priority: {rule.get('priority', 'unknown')}",
        ],
        "commands": [command for command in commands if isinstance(command, list)],
    }


def step_from_fix_candidate(candidate: FixCandidate, index: int) -> FixPlanStep:
    candidate_id = str(candidate.get("id") or f"fix-{index + 1}")
    risk = normalize_risk(candidate.get("risk_level"))
    evidence = []

    source_finding_ids = candidate.get("source_finding_ids", [])
    if isinstance(source_finding_ids, list):
        evidence.extend(f"Source finding: {finding_id}" for finding_id in source_finding_ids if finding_id)

    evidence_ids = candidate.get("evidence_ids", [])
    if isinstance(evidence_ids, list):
        evidence.extend(f"Evidence: {evidence_id}" for evidence_id in evidence_ids if evidence_id)

    local_validation = str(candidate.get("local_validation") or "")
    if local_validation:
        evidence.append(f"Local validation: {local_validation}")

    preconditions = candidate.get("preconditions", [])
    if isinstance(preconditions, list):
        evidence.extend(f"Precondition: {item}" for item in preconditions if item)

    return {
        "id": f"candidate-{index + 1}-{candidate_id}",
        "title": str(candidate.get("title") or candidate_id),
        "source": "fix_candidate",
        "action_type": str(candidate.get("action_type") or "manual-review"),
        "summary": str(candidate.get("summary") or "Fix-Kandidat aus validierten Findings."),
        "package": "",
        "risk_level": risk,
        "requires_approval": bool(candidate.get("requires_approval", risk != "low")),
        "status": "proposed",
        "evidence": evidence[:12],
        "commands": [],
    }


def fallback_step(state: OCFixState, package: str | None) -> FixPlanStep:
    terms = []
    signature = state.get("signature", {})
    if isinstance(signature, dict):
        terms.extend(str(term) for term in signature.get("search_terms", []) if term)
        terms.extend(str(term) for term in signature.get("error_terms", []) if term)

    return {
        "id": "manual-review-1",
        "title": "Weitere read-only Evidenz sammeln",
        "source": "fallback",
        "action_type": "manual-review",
        "summary": "Keine belastbare Regel hat einen konkreten Fix-Plan geliefert; zuerst zusätzliche read-only Checks ausführen.",
        "package": package or "",
        "risk_level": "low",
        "requires_approval": False,
        "status": "proposed",
        "evidence": terms[:8],
        "commands": [],
    }


def verification_steps(state: OCFixState, package: str | None, rules: List[RuleMatch]) -> List[FixPlanStep]:
    candidates = fix_candidates_from_state(state)
    if candidates:
        steps: List[FixPlanStep] = []
        for index, candidate in enumerate(candidates[:3], start=1):
            verification = candidate.get("verification", [])
            if not isinstance(verification, list) or not verification:
                continue
            steps.append(
                {
                    "id": f"verify-candidate-{index}",
                    "title": f"Fix-Kandidat {index} verifizieren",
                    "source": "fix_candidate",
                    "action_type": "read-only-check",
                    "summary": " ".join(str(item) for item in verification if item),
                    "package": "",
                    "risk_level": "low",
                    "requires_approval": False,
                    "status": "proposed",
                    "evidence": [
                        f"Source finding: {finding_id}"
                        for finding_id in candidate.get("source_finding_ids", [])
                        if finding_id
                    ][:8]
                    if isinstance(candidate.get("source_finding_ids", []), list)
                    else [],
                    "commands": [],
                }
            )
        if steps:
            return steps

    ran = state.get("ran_probes", []) or []
    evidence = [f"Ran probe: {probe}" for probe in ran if isinstance(probe, str)]
    if is_media_image_context(state, rules):
        return [
            {
                "id": "verify-media-config-1",
                "title": "Media-Image-Config read-only prüfen",
                "source": "generated_verification",
                "action_type": "read-only-check",
                "summary": "Nach einem freigegebenen Config-Fix tools.media.image und agents.defaults.imageModel erneut strukturiert prüfen.",
                "package": "",
                "risk_level": "low",
                "requires_approval": False,
                "status": "proposed",
                "evidence": evidence[:8],
                "commands": [],
            },
            {
                "id": "verify-media-logs-2",
                "title": "Media-Timeout-Logs prüfen",
                "source": "generated_verification",
                "action_type": "read-only-check",
                "summary": "Nach Gateway-Neustart prüfen, dass keine image description timed out- oder dropped image(s)-Warnungen mehr auftreten.",
                "package": "",
                "risk_level": "low",
                "requires_approval": False,
                "status": "proposed",
                "evidence": evidence[:8],
                "commands": [],
            },
        ]

    package_text = f" für `{package}`" if package else ""
    title = "Modulauflösung erneut read-only prüfen" if package else "Read-only Evidenz erneut prüfen"
    summary = (
        f"Nach einem freigegebenen Fix die Node-/npm-Modulauflösung{package_text} erneut prüfen."
        if package
        else "Nach einem freigegebenen Fix die relevanten read-only Probes erneut prüfen."
    )
    return [
        {
            "id": "verify-read-only-1",
            "title": title,
            "source": "generated_verification",
            "action_type": "read-only-check",
            "summary": summary,
            "package": package or "",
            "risk_level": "low",
            "requires_approval": False,
            "status": "proposed",
            "evidence": evidence[:8],
            "commands": [],
        },
        {
            "id": "verify-read-only-2",
            "title": "OpenClaw-Logs auf verschwundene Fehlersignatur prüfen",
            "source": "generated_verification",
            "action_type": "read-only-check",
            "summary": "Nach einem freigegebenen Fix Sessions, Gateway-Logs und lokale Suchtreffer erneut prüfen.",
            "package": package or "",
            "risk_level": "low",
            "requires_approval": False,
            "status": "proposed",
            "evidence": evidence[:8],
            "commands": [],
        },
    ]


def build_fix_plan(state: OCFixState) -> FixPlan:
    rules = matched_rules_from_state(state)
    package = infer_npm_package(state) if is_npm_context(state, rules) else None
    candidates = fix_candidates_from_state(state)
    steps = [step_from_fix_candidate(candidate, index) for index, candidate in enumerate(candidates)]
    if not steps:
        steps = [step_from_rule(rule, index, package) for index, rule in enumerate(rules)]
    if not steps:
        steps = [fallback_step(state, package)]

    step_risks = [step.get("risk_level", "medium") for step in steps]
    risk_level = max_risk([normalize_risk(risk) for risk in step_risks])
    requires_approval = any(bool(step.get("requires_approval")) for step in steps)
    source_rules = [str(rule.get("id")) for rule in rules if rule.get("id")]

    return {
        "schema_version": "ocfix.fix_plan.v1",
        "status": "draft",
        "title": "OCFix structured fix plan",
        "summary": "Nicht ausführen, bevor Safety/Approval den Plan freigegeben hat.",
        "risk_level": risk_level,
        "requires_approval": requires_approval,
        "source_rules": source_rules,
        "steps": steps,
        "verification": verification_steps(state, package, rules),
        "notes": [
            "Dieser Plan ist maschinenlesbare Diagnose-Ausgabe, keine Ausführungsfreigabe.",
            "Fix-Kandidaten aus lokal validierten Findings haben Vorrang vor Regel-Templates.",
            "Riskante Änderungen müssen in einem späteren Safety/Approval-Schritt separat bestätigt werden.",
        ],
    }
