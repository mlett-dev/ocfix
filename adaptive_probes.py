from __future__ import annotations

from typing import Iterable, List, Mapping

from findings import findings_from_state
from ocfix_probes import ProbeSpec
from ocfix_types import Finding, OCFixState

CLAIM_TYPE_PROBES: dict[str, list[str]] = {
    "config_key": ["openclaw_media_image_config", "configs"],
    "version_signal": ["versions"],
    "known_issue": ["local_search", "recent_sessions", "services"],
    "workaround": ["configs", "processes"],
    "missing_local_evidence": ["local_search", "recent_sessions"],
}


def unique_probe_names(names: Iterable[str]) -> List[str]:
    seen: set[str] = set()
    result: List[str] = []
    for name in names:
        if not name or name in seen:
            continue
        seen.add(name)
        result.append(name)
    return result


def model_probe_hints(finding: Finding) -> List[str]:
    claim = str(finding.get("claim") or "").lower()
    if any(token in claim for token in ["ollama", "model", "image_model", "imagemodel", "vision model"]):
        return ["ollama_model_check", "ollama_tags", "ollama_status"]
    return []


def probes_that_validate_claim(registry: Mapping[str, ProbeSpec], claim_type: str) -> List[str]:
    names: List[str] = []
    for name, spec in registry.items():
        if claim_type in spec.validates_claim_types:
            names.append(name)
    return names


def adaptive_probe_candidates(
    state: OCFixState,
    registry: Mapping[str, ProbeSpec],
    *,
    available_probe_names: Iterable[str],
    limit: int = 3,
) -> List[str]:
    available = set(available_probe_names)
    ranked: List[str] = []

    for finding in findings_from_state(state):
        if finding.get("local_validation") != "not_checked":
            continue

        explicit = finding.get("recommended_next_probe_names", [])
        if isinstance(explicit, list):
            ranked.extend(str(name) for name in explicit)

        claim_type = str(finding.get("claim_type") or "")
        ranked.extend(CLAIM_TYPE_PROBES.get(claim_type, []))
        ranked.extend(model_probe_hints(finding))
        ranked.extend(probes_that_validate_claim(registry, claim_type))

    return [name for name in unique_probe_names(ranked) if name in available][:limit]
