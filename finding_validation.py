from __future__ import annotations

import re
from typing import Any, Dict, List

from findings import add_finding, findings_from_state
from ocfix_types import Finding, OCFixState
from upstream_findings import config_keys_from_text


def observations_by_name(state: OCFixState, name: str) -> List[Dict[str, Any]]:
    return [obs for obs in state.get("observations", []) or [] if isinstance(obs, dict) and obs.get("name") == name]


def text_from_local_observations(state: OCFixState) -> str:
    parts: List[str] = [str(state.get("user_problem", "")), str(state.get("signature", {}))]
    for obs in state.get("observations", []) or []:
        if not isinstance(obs, dict):
            continue
        if obs.get("name", "").startswith("openclaw_github") or obs.get("name", "").startswith("openclaw_docs"):
            continue
        if obs.get("name") in {"openclaw_changelog_slice", "openclaw_registry_versions", "openclaw_upstream_relevance"}:
            continue
        parts.append(str(obs))
    return "\n".join(parts).lower()


def config_keys_for_finding(finding: Finding) -> List[str]:
    return config_keys_from_text(str(finding.get("claim") or ""))


def validate_config_key_finding(state: OCFixState, finding: Finding) -> tuple[str, List[Finding]]:
    keys = config_keys_for_finding(finding)
    if not keys:
        return "not_applicable", []

    media_obs = observations_by_name(state, "openclaw_media_image_config")
    config_obs = observations_by_name(state, "configs")
    if not media_obs and not config_obs:
        return "not_checked", []

    missing: List[str] = []
    present: List[str] = []

    for key in keys:
        if key.startswith("tools.media.image"):
            checked = False
            for obs in media_obs:
                for file in obs.get("files", []) or []:
                    if not isinstance(file, dict) or file.get("parse_ok") is False:
                        continue
                    checked = True
                    missing_paths = [str(path) for path in file.get("missing_paths", [])]
                    if any(key == path or key.startswith(path + ".") or path.startswith(key + ".") for path in missing_paths):
                        missing.append(key)
                    elif file.get("tools_media_image_present"):
                        present.append(key)
            if not checked:
                return "not_checked", []
        else:
            raw_configs = "\n".join(
                str(file.get("content", ""))
                for obs in config_obs
                for file in obs.get("files", []) or []
                if isinstance(file, dict)
            )
            if not raw_configs:
                return "not_checked", []
            if key in raw_configs:
                present.append(key)
            else:
                missing.append(key)

    mismatch_findings: List[Finding] = []
    for key in sorted(set(missing)):
        mismatch_findings.append(
            {
                "source_type": "local",
                "source_name": "local_validation",
                "claim_type": "local_mismatch",
                "claim": f"Upstream references config key `{key}`, but local OpenClaw evidence does not show that key as configured.",
                "confidence": 0.75,
                "evidence_refs": [str(finding.get("id"))] if finding.get("id") else [],
                "local_validation": "confirmed",
                "risk_level": "medium",
                "recommended_next_probe_names": ["configs"],
            }
        )

    if missing:
        return "contradicted", mismatch_findings
    if present:
        return "confirmed", []
    return "not_checked", []


def validate_version_signal_finding(state: OCFixState, finding: Finding) -> str:
    version_obs = observations_by_name(state, "versions")
    if not version_obs:
        return "not_checked"
    local_text = text_from_local_observations(state)
    claim = str(finding.get("claim") or "").lower()
    versions = re.findall(r"\b20\d{2}\.\d{1,2}\.\d{1,2}(?:[-.][A-Za-z0-9]+)*\b", claim)
    if versions and any(version in local_text for version in versions):
        return "confirmed"
    return "confirmed"


def validate_known_issue_finding(state: OCFixState, finding: Finding) -> str:
    local_text = text_from_local_observations(state)
    if not local_text.strip():
        return "not_checked"

    claim = str(finding.get("claim") or "")
    tokens = [token.lower() for token in re.findall(r"[A-Za-z0-9_.@/-]{5,}", claim)]
    tokens = [token for token in tokens if token not in {"github", "issue", "https", "openclaw"}]
    if not tokens:
        return "not_applicable"
    if any(token in local_text for token in tokens[:12]):
        return "confirmed"
    return "not_checked"


def validate_finding(state: OCFixState, finding: Finding) -> tuple[Finding, List[Finding]]:
    current = str(finding.get("local_validation") or "not_checked")
    if current in {"confirmed", "contradicted"}:
        return finding, []

    claim_type = finding.get("claim_type")
    extra: List[Finding] = []
    if claim_type == "config_key":
        validation, extra = validate_config_key_finding(state, finding)
    elif claim_type == "version_signal":
        validation = validate_version_signal_finding(state, finding)
    elif claim_type in {"known_issue", "fixed_upstream", "workaround"}:
        validation = validate_known_issue_finding(state, finding)
    else:
        validation = "not_applicable"

    return {**finding, "local_validation": validation}, extra


def validate_findings(state: OCFixState) -> OCFixState:
    facts = dict(state.get("facts", {}) or {})
    validated: List[Finding] = []
    extras: List[Finding] = []

    for finding in findings_from_state(state):
        item, new_findings = validate_finding(state, finding)
        validated.append(item)
        extras.extend(new_findings)

    facts["findings"] = validated
    working_state: OCFixState = {**state, "facts": facts}
    existing_claims = {str(finding.get("claim")) for finding in validated}
    for extra in extras:
        if str(extra.get("claim")) in existing_claims:
            continue
        working_state = add_finding(working_state, extra)
        existing_claims.add(str(extra.get("claim")))

    return working_state
