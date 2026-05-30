from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import yaml

from config import RULES_DIR
from ocfix_types import OCFixState
from state import current_evidence_text

VALID_PRIORITIES = {"critical", "high", "medium", "normal", "low"}
VALID_RISKS = {"low", "medium", "high"}
VALID_TEST_OUTCOMES = {"positive", "negative"}


def rule_id_from_path(path: str) -> str:
    return Path(path).stem if path else "unknown"


def load_rules() -> List[Dict[str, Any]]:
    RULES_DIR.mkdir(parents=True, exist_ok=True)

    rules: List[Dict[str, Any]] = []

    for p in sorted(RULES_DIR.glob("*.yaml")) + sorted(RULES_DIR.glob("*.yml")):
        try:
            data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            if isinstance(data, dict):
                data["_path"] = str(p)
                rules.append(data)
        except Exception as e:
            rules.append(
                {
                    "id": f"invalid-rule:{p.name}",
                    "_path": str(p),
                    "_error": str(e),
                }
            )

    return rules


def rule_matches(rule: Dict[str, Any], text: str) -> bool:
    if rule.get("_error"):
        return False

    triggers = rule.get("triggers", {}) or {}
    text_l = text.lower()

    any_terms = triggers.get("any", []) or []
    all_terms = triggers.get("all", []) or []
    context_terms = triggers.get("context", []) or []

    if any_terms:
        if not any(str(t).lower() in text_l for t in any_terms):
            return False

    if all_terms:
        if not all(str(t).lower() in text_l for t in all_terms):
            return False

    if context_terms:
        if not all(str(t).lower() in text_l for t in context_terms):
            return False

    return bool(any_terms or all_terms or context_terms)


def validate_rule_schema(rule: Dict[str, Any]) -> List[str]:
    errors: List[str] = []
    path = str(rule.get("_path", ""))

    if rule.get("_error"):
        return [str(rule["_error"])]

    for field in ["id", "title", "category", "priority", "triggers", "probes", "recommended_fix", "risk"]:
        if field not in rule:
            errors.append(f"{rule_id_from_path(path)}: missing required field {field}")

    if not isinstance(rule.get("id"), str) or not str(rule.get("id", "")).strip():
        errors.append(f"{rule_id_from_path(path)}: id must be a non-empty string")

    priority = str(rule.get("priority", ""))
    if priority and priority not in VALID_PRIORITIES:
        errors.append(f"{rule.get('id', rule_id_from_path(path))}: invalid priority {priority}")

    risk = str(rule.get("risk", ""))
    if risk and risk not in VALID_RISKS:
        errors.append(f"{rule.get('id', rule_id_from_path(path))}: invalid risk {risk}")

    triggers = rule.get("triggers")
    if not isinstance(triggers, dict):
        errors.append(f"{rule.get('id', rule_id_from_path(path))}: triggers must be a mapping")
    else:
        trigger_terms = []
        for key in ["any", "all", "context"]:
            terms = triggers.get(key, []) or []
            if terms and not isinstance(terms, list):
                errors.append(f"{rule.get('id', rule_id_from_path(path))}: triggers.{key} must be a list")
            elif isinstance(terms, list):
                trigger_terms.extend(terms)
        if not trigger_terms:
            errors.append(f"{rule.get('id', rule_id_from_path(path))}: at least one trigger term is required")

    probes = rule.get("probes", [])
    if not isinstance(probes, list) or not probes:
        errors.append(f"{rule.get('id', rule_id_from_path(path))}: probes must be a non-empty list")

    recommended_fix = rule.get("recommended_fix")
    if not isinstance(recommended_fix, dict):
        errors.append(f"{rule.get('id', rule_id_from_path(path))}: recommended_fix must be a mapping")
    elif not recommended_fix.get("summary"):
        errors.append(f"{rule.get('id', rule_id_from_path(path))}: recommended_fix.summary is required")

    tests = rule.get("tests")
    if not isinstance(tests, dict):
        errors.append(f"{rule.get('id', rule_id_from_path(path))}: tests with positive/negative cases are required")
    else:
        for outcome in VALID_TEST_OUTCOMES:
            cases = tests.get(outcome, [])
            if not isinstance(cases, list) or not cases:
                errors.append(f"{rule.get('id', rule_id_from_path(path))}: tests.{outcome} must be a non-empty list")
            else:
                for index, case in enumerate(cases, start=1):
                    if not isinstance(case, dict) or not str(case.get("text", "")).strip():
                        errors.append(
                            f"{rule.get('id', rule_id_from_path(path))}: tests.{outcome}[{index}] must contain text"
                        )

    return errors


def run_rule_tests(rule: Dict[str, Any]) -> Dict[str, Any]:
    cases = []
    failures = []
    tests = rule.get("tests", {}) if isinstance(rule.get("tests"), dict) else {}
    for outcome in ["positive", "negative"]:
        expected = outcome == "positive"
        for index, case in enumerate(tests.get(outcome, []) or [], start=1):
            text = str(case.get("text", "")) if isinstance(case, dict) else ""
            actual = rule_matches(rule, text)
            ok = actual is expected
            item = {
                "name": str(case.get("name") or f"{outcome}-{index}") if isinstance(case, dict) else f"{outcome}-{index}",
                "outcome": outcome,
                "expected": expected,
                "actual": actual,
                "ok": ok,
            }
            cases.append(item)
            if not ok:
                failures.append(item)

    return {
        "rule_id": rule.get("id", rule_id_from_path(str(rule.get("_path", "")))),
        "ok": not failures,
        "cases": cases,
        "failures": failures,
    }


def validate_rules(rules: List[Dict[str, Any]]) -> Dict[str, Any]:
    results = []
    schema_errors: List[str] = []
    test_failures = []
    for rule in rules:
        errors = validate_rule_schema(rule)
        test_result = run_rule_tests(rule) if not errors else {"ok": False, "cases": [], "failures": []}
        results.append(
            {
                "rule_id": rule.get("id", rule_id_from_path(str(rule.get("_path", "")))),
                "path": rule.get("_path", ""),
                "schema_ok": not errors,
                "schema_errors": errors,
                "tests_ok": bool(test_result.get("ok")),
                "test_cases": test_result.get("cases", []),
                "test_failures": test_result.get("failures", []),
            }
        )
        schema_errors.extend(errors)
        test_failures.extend(test_result.get("failures", []))

    return {
        "schema_version": "ocfix.rule_validation.v1",
        "ok": not schema_errors and not test_failures,
        "rules_checked": len(rules),
        "schema_errors": schema_errors,
        "test_failures": test_failures,
        "results": results,
    }


def validate_rule_candidate(rule: Dict[str, Any]) -> List[str]:
    errors = validate_rule_schema(rule)
    risks = rule.get("false_positive_risks")
    if not isinstance(risks, list) or not risks:
        errors.append(f"{rule.get('id', 'candidate')}: false_positive_risks must be a non-empty list")
    elif not all(str(risk).strip() for risk in risks):
        errors.append(f"{rule.get('id', 'candidate')}: false_positive_risks entries must be non-empty")
    return errors


def match_rules(state: OCFixState) -> List[Dict[str, Any]]:
    text = current_evidence_text(state)
    matched = []

    for rule in load_rules():
        if rule_matches(rule, text):
            matched.append(
                {
                    "id": rule.get("id", "unknown"),
                    "title": rule.get("title", ""),
                    "category": rule.get("category", ""),
                    "priority": rule.get("priority", "normal"),
                    "risk": rule.get("risk", "medium"),
                    "probes": rule.get("probes", []) or [],
                    "recommended_fix": rule.get("recommended_fix", {}),
                    "path": rule.get("_path", ""),
                }
            )

    priority_rank = {
        "critical": 0,
        "high": 1,
        "medium": 2,
        "normal": 3,
        "low": 4,
    }

    matched.sort(key=lambda r: priority_rank.get(str(r.get("priority", "normal")), 3))
    return matched[:8]


def flatten_rule_probes(matched_rules: List[Dict[str, Any]]) -> List[str]:
    result: List[str] = []

    for rule in matched_rules:
        for probe in rule.get("probes", []) or []:
            if probe not in result:
                result.append(probe)

    return result


def probe_rules(state: OCFixState) -> Dict[str, Any]:
    rules = load_rules()
    matched = match_rules(state)
    validation = validate_rules(rules)

    return {
        "name": "rules",
        "rules_loaded": [
            {
                "id": r.get("id", "unknown"),
                "path": r.get("_path", ""),
                "error": r.get("_error"),
            }
            for r in rules
        ],
        "matched_rules": matched,
        "validation": {
            "ok": validation["ok"],
            "schema_errors": validation["schema_errors"],
            "test_failures": validation["test_failures"],
        },
    }
