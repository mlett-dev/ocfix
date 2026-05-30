from __future__ import annotations

import json
import re
from typing import Any, List, Optional

from common import cap
from ocfix_types import OCFixState


def state_as_text(state: OCFixState, limit: int = 60000) -> str:
    parts = [
        state.get("user_problem", ""),
        json.dumps(state.get("signature", {}), ensure_ascii=False),
        json.dumps(state.get("facts", {}), ensure_ascii=False),
        json.dumps(state.get("observations", []), ensure_ascii=False),
    ]
    return cap("\n\n".join(parts), limit)


def current_evidence_text(state: OCFixState, limit: int = 60000) -> str:
    parts = [
        state.get("user_problem", ""),
        json.dumps(state.get("signature", {}), ensure_ascii=False),
    ]
    return cap("\n\n".join(parts), limit)


def extract_npm_package_from_text(text: str) -> Optional[str]:
    patterns = [
        r"Cannot find package ['\"]([^'\"]+)['\"]",
        r"Cannot find module ['\"]([^'\"]+)['\"]",
        r"ERR_MODULE_NOT_FOUND.*?['\"]([^'\"]+)['\"]",
        r"import\(['\"]([^'\"]+)['\"]\)",
        r"require\(['\"]([^'\"]+)['\"]\)",
    ]

    for pat in patterns:
        m = re.search(pat, text, re.S)
        if m:
            pkg = m.group(1).strip()

            # Keine relativen/lokalen Imports als npm-Paket behandeln.
            if pkg.startswith(".") or pkg.startswith("/") or pkg.startswith("file:"):
                continue

            # Scope packages erlauben: @scope/name
            if re.match(r"^(@[A-Za-z0-9_.-]+/)?[A-Za-z0-9_.-]+$", pkg):
                return pkg

    return None


def extract_npm_package_from_values(values: List[Any]) -> Optional[str]:
    for value in values:
        if value is None:
            continue

        if isinstance(value, (dict, list)):
            text = json.dumps(value, ensure_ascii=False)
        else:
            text = str(value)

        pkg = extract_npm_package_from_text(text)
        if pkg:
            return pkg

    return None


def infer_npm_package(state: OCFixState) -> Optional[str]:
    sig = state.get("signature", {}) or {}
    primary: List[Any] = [state.get("user_problem", "")]

    if isinstance(sig, dict):
        for key in ("summary", "error_terms", "search_terms", "raw"):
            primary.append(sig.get(key))

    pkg = extract_npm_package_from_values(primary)
    if pkg:
        return pkg

    observations: List[Any] = []
    for obs in state.get("observations", []) or []:
        if not isinstance(obs, dict):
            continue
        if obs.get("name") in {"rules", "rag_context"}:
            continue
        observations.append(obs)

    return extract_npm_package_from_values(observations)


def build_search_terms(state: OCFixState) -> List[str]:
    sig = state.get("signature", {}) or {}
    terms: List[str] = []

    for key in ("search_terms", "error_terms", "likely_domains"):
        val = sig.get(key)
        if isinstance(val, list):
            terms.extend([str(x) for x in val])
        elif isinstance(val, str):
            terms.append(val)

    problem = state.get("user_problem", "")

    quoted = re.findall(r"'([^']{4,120})'|\"([^\"]{4,120})\"", problem)
    for a, b in quoted:
        terms.append(a or b)

    for token in re.findall(r"[A-Za-z0-9_.@/-]{8,}", problem):
        if any(c in token for c in "./-_@"):
            terms.append(token)

    cleaned = []
    for t in terms:
        t = t.strip()
        if 4 <= len(t) <= 140 and t not in cleaned:
            cleaned.append(t)

    return cleaned[:12]
