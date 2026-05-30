from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Literal, Mapping, Optional

from ocfix_types import OCFixState, ProbeObservation, ProbeRisk

ProbeKind = Literal["local", "web", "rag", "rule", "meta"]
ProbeResult = Dict[str, Any]
ProbeFn = Callable[[OCFixState], ProbeResult]
TraceFn = Callable[[Optional[str], str, Dict[str, Any]], None]
RedactFn = Callable[[str], str]


@dataclass(frozen=True)
class ProbeSpec:
    name: str
    description: str
    fn: ProbeFn
    kind: ProbeKind = "local"
    read_only: bool = True
    requires_web: bool = False
    requires_rag: bool = False
    risk_level: ProbeRisk = "low"
    timeout_seconds: Optional[int] = None
    components: tuple[str, ...] = ()
    produces_claim_types: tuple[str, ...] = ()
    validates_claim_types: tuple[str, ...] = ()
    cost: Literal["low", "medium", "high"] = "low"
    privacy_level: Literal["low", "medium", "high"] = "low"

    def catalog_entry(self) -> Dict[str, Any]:
        return {
            "description": self.description,
            "kind": self.kind,
            "read_only": self.read_only,
            "requires_web": self.requires_web,
            "requires_rag": self.requires_rag,
            "risk_level": self.risk_level,
            "timeout_seconds": self.timeout_seconds,
            "components": list(self.components),
            "produces_claim_types": list(self.produces_claim_types),
            "validates_claim_types": list(self.validates_claim_types),
            "cost": self.cost,
            "privacy_level": self.privacy_level,
        }


def register_probe(
    registry: Dict[str, ProbeSpec],
    name: str,
    description: str,
    fn: ProbeFn,
    *,
    kind: ProbeKind = "local",
    read_only: bool = True,
    requires_web: bool = False,
    requires_rag: bool = False,
    risk_level: ProbeRisk = "low",
    timeout_seconds: Optional[int] = None,
    components: Iterable[str] = (),
    produces_claim_types: Iterable[str] = (),
    validates_claim_types: Iterable[str] = (),
    cost: Literal["low", "medium", "high"] = "low",
    privacy_level: Literal["low", "medium", "high"] = "low",
) -> None:
    if name in registry:
        raise ValueError(f"duplicate probe registered: {name}")
    registry[name] = ProbeSpec(
        name=name,
        description=description,
        fn=fn,
        kind=kind,
        read_only=read_only,
        requires_web=requires_web,
        requires_rag=requires_rag,
        risk_level=risk_level,
        timeout_seconds=timeout_seconds,
        components=tuple(str(item) for item in components if item),
        produces_claim_types=tuple(str(item) for item in produces_claim_types if item),
        validates_claim_types=tuple(str(item) for item in validates_claim_types if item),
        cost=cost,
        privacy_level=privacy_level,
    )


def probe_catalog(registry: Mapping[str, ProbeSpec], *, exclude: Iterable[str] = ()) -> Dict[str, str]:
    excluded = set(exclude)
    return {name: spec.description for name, spec in registry.items() if name not in excluded}


def probe_names(registry: Mapping[str, ProbeSpec]) -> List[str]:
    return list(registry.keys())


def probe_descriptions(registry: Mapping[str, ProbeSpec]) -> Dict[str, Dict[str, Any]]:
    return {name: spec.catalog_entry() for name, spec in registry.items()}


def run_probe(
    registry: Mapping[str, ProbeSpec],
    name: str,
    state: OCFixState,
    *,
    trace_event: Optional[TraceFn] = None,
    redact: Optional[RedactFn] = None,
) -> ProbeObservation:
    spec = registry.get(name)
    if spec is None:
        return {
            "name": name,
            "ok": False,
            "probe_error": True,
            "error": f"unknown probe: {name}",
        }

    start = time.monotonic()
    thread_id = state.get("thread_id")

    if trace_event is not None:
        trace_event(
            thread_id,
            "probe_start",
            {
                "name": name,
                "description": spec.description,
                "probe_kind": spec.kind,
                "read_only": spec.read_only,
                "requires_web": spec.requires_web,
                "requires_rag": spec.requires_rag,
                "risk_level": spec.risk_level,
            },
        )

    try:
        result = spec.fn(state)
        if not isinstance(result, dict):
            result = {
                "name": name,
                "ok": False,
                "probe_error": True,
                "error": f"probe returned {type(result).__name__}, expected dict",
            }
    except Exception as e:
        message = str(e)
        if redact is not None:
            message = redact(message)
        result = {
            "name": name,
            "ok": False,
            "probe_error": True,
            "exception_type": type(e).__name__,
            "error": message,
            "description": spec.description,
        }

    duration = round(time.monotonic() - start, 3)
    result.setdefault("name", name)
    result["_probe"] = {
        "name": name,
        "description": spec.description,
        "duration_seconds": duration,
        "read_only": spec.read_only,
        "requires_web": spec.requires_web,
        "requires_rag": spec.requires_rag,
        "risk_level": spec.risk_level,
        "ok": not bool(result.get("probe_error")),
    }

    if trace_event is not None:
        trace_event(
            thread_id,
            "probe_end",
            {
                "name": name,
                "duration_seconds": duration,
                "probe_error": bool(result.get("probe_error")),
                "error": result.get("error"),
            },
        )

    return result


def append_probe_result(
    state: OCFixState,
    name: str,
    result: ProbeObservation,
) -> OCFixState:
    observations = list(state.get("observations", []))
    ran = list(state.get("ran_probes", []))

    observations.append(result)
    if name not in ran:
        ran.append(name)

    return {
        **state,
        "observations": observations,
        "ran_probes": ran,
    }
