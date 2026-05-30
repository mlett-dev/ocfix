from __future__ import annotations

import json
import re
from pathlib import Path
from typing import List

from langgraph.graph import END, START, StateGraph

from adaptive_probes import adaptive_probe_candidates
from common import is_rag_auto_index_enabled, is_rag_enabled, is_web_enabled, rag_auto_index_sources
from config import EMBEDDING_MODEL, RAG_AUTO_INDEX_LIMIT
from llm import llm_json
from ocfix_probes import append_probe_result, probe_catalog, probe_descriptions
from ocfix_types import OCFixState
from probes.registry import PROBES, run_registered_probe
from rag.index import rag_index_sources
from reports import build_report_node, find_related_reports
from rules import flatten_rule_probes
from synthesis import synthesize_findings
from targets import probe_catalog_for_target
from upstream_findings import add_upstream_findings_for_observation
from finding_validation import validate_findings

ALLOWED_AFFECTED_COMPONENTS = {"matrix", "browser", "gateway", "ollama", "npm", "node", "profile", "unknown"}
ALLOWED_SEVERITIES = {"low", "medium", "high"}


def normalize_signature(sig: dict) -> dict:
    normalized = dict(sig)
    affected = str(normalized.get("affected_component") or "unknown").strip().lower()
    candidates = [part.strip() for part in re.split(r"[|,/+ ]+", affected) if part.strip()]
    normalized["affected_component"] = next(
        (candidate for candidate in candidates if candidate in ALLOWED_AFFECTED_COMPONENTS),
        affected if affected in ALLOWED_AFFECTED_COMPONENTS else "unknown",
    )

    severity = str(normalized.get("severity") or "medium").strip().lower()
    normalized["severity"] = severity if severity in ALLOWED_SEVERITIES else "medium"

    errors = [
        error
        for error in normalized.get("schema_error", []) or []
        if not (
            str(error).startswith("affected_component must be one of:")
            or str(error).startswith("severity must be one of:")
        )
    ]
    if errors:
        normalized["schema_error"] = errors
    else:
        normalized.pop("schema_error", None)
    return normalized


def collect_context(state: OCFixState) -> OCFixState:
    facts = dict(state.get("facts", {}))
    observations = list(state.get("observations", []))
    ran_probes = list(state.get("ran_probes", []))

    base_probes = ["versions", "recent_sessions"]

    working_state: OCFixState = {
        **state,
        "facts": facts,
        "observations": observations,
        "ran_probes": ran_probes,
    }

    for probe_name in base_probes:
        result = run_registered_probe(probe_name, working_state)
        working_state = append_probe_result(working_state, probe_name, result)
        observations = list(working_state.get("observations", []))
        ran_probes = list(working_state.get("ran_probes", []))

    facts["related_reports"] = find_related_reports(state["user_problem"])

    return {
        **state,
        "round": state.get("round", 0),
        "facts": facts,
        "observations": observations,
        "ran_probes": ran_probes,
    }


def collect_web_context_node(state: OCFixState) -> OCFixState:
    if not is_web_enabled(state):
        return state

    # Diese Reihenfolge ist wichtig: Details/Kommentare/Docs-Seiten/Relevanzbewertung
    # nutzen vorherige Suchergebnisse aus demselben Lauf.
    web_probes = [
        "openclaw_github_releases",
        "openclaw_registry_versions",
        "openclaw_changelog_slice",
        "openclaw_github_issues",
        "openclaw_github_issue_comments",
        "openclaw_github_prs",
        "openclaw_github_pr_details",
        "openclaw_docs_search",
        "openclaw_docs_pages",
        "openclaw_upstream_relevance",
    ]

    working_state = state
    for probe_name in web_probes:
        if probe_name in working_state.get("ran_probes", []):
            continue
        result = run_registered_probe(probe_name, working_state)
        working_state = append_probe_result(working_state, probe_name, result)
        working_state = add_upstream_findings_for_observation(working_state, result)

    return working_state


def extract_signature_node(state: OCFixState) -> OCFixState:
    system = """
Du bist ein präziser Diagnose-Assistent für lokale OpenClaw/Ollama/Linux-Probleme.
Extrahiere nur die Fehlersignatur.
Antworte ausschließlich als valides JSON.
"""

    user = f"""
Problem des Users:
{state["user_problem"]}

Bisherige Beobachtungen:
{json.dumps(state.get("observations", []), ensure_ascii=False)[:20000]}

Gib JSON in dieser Form zurück:
{{
  "summary": "kurze Zusammenfassung",
  "affected_component": "matrix|browser|gateway|ollama|npm|node|profile|unknown",
  "error_terms": ["exakte Fehlermeldungen oder wichtige Tokens"],
  "search_terms": ["lokale Suchbegriffe"],
  "likely_domains": ["npm module resolution", "systemd", "..."],
  "severity": "low|medium|high"
}}
"""

    sig = llm_json(
        system,
        user,
        label="extract_signature",
        thread_id=state.get("thread_id"),
        required={
            "summary": str,
            "affected_component": str,
            "error_terms": list,
            "search_terms": list,
            "likely_domains": list,
            "severity": str,
        },
        enum_values={
            "affected_component": ALLOWED_AFFECTED_COMPONENTS,
            "severity": ALLOWED_SEVERITIES,
        },
    )
    sig = normalize_signature(sig)
    return {**state, "signature": sig}


def match_rules_node(state: OCFixState) -> OCFixState:
    result = run_registered_probe("rules", state)
    matched = result.get("matched_rules", [])
    if not isinstance(matched, list):
        matched = []

    facts = dict(state.get("facts", {}))
    facts["matched_rules"] = matched
    facts["rule_suggested_probes"] = flatten_rule_probes(matched)

    next_state = append_probe_result(state, "rules", result)

    return {
        **next_state,
        "facts": facts,
    }


def retrieve_rag_node(state: OCFixState) -> OCFixState:
    if not is_rag_enabled(state):
        return state

    ran = list(state.get("ran_probes", []))
    if "rag_context" in ran:
        return state

    result = run_registered_probe("rag_context", state)
    next_state = append_probe_result(state, "rag_context", result)
    return add_upstream_findings_for_observation(next_state, result)


def investigate_node(state: OCFixState) -> OCFixState:
    already = set(state.get("ran_probes", []))

    target_name = str(state.get("target") or "openclaw")
    target_probes = probe_catalog_for_target(target_name, PROBES)
    available_probes = probe_catalog(target_probes, exclude=already)
    available_probe_metadata = {
        name: metadata for name, metadata in probe_descriptions(target_probes).items() if name in available_probes
    }
    adaptive_wanted = adaptive_probe_candidates(
        state,
        target_probes,
        available_probe_names=available_probes,
        limit=3,
    )

    system = """
Du bist ein vorsichtiger SRE-Investigator.
Du darfst keine Fixes ausführen.
Du darfst nur Hypothesen bilden und aus der vorgegebenen Probe-Liste auswählen.
Antworte ausschließlich als valides JSON.
"""

    user = f"""
Problem:
{state["user_problem"]}

Fehlersignatur:
{json.dumps(state.get("signature", {}), ensure_ascii=False)}

Facts:
{json.dumps(state.get("facts", {}), ensure_ascii=False)[:12000]}

Gematchte Diagnose-Regeln:
{json.dumps(state.get("facts", {}).get("matched_rules", []), ensure_ascii=False)}

Regelbasierte Probe-Vorschläge:
{json.dumps(state.get("facts", {}).get("rule_suggested_probes", []), ensure_ascii=False)}

Finding-basierte Probe-Vorschläge:
{json.dumps(adaptive_wanted, ensure_ascii=False)}

Beobachtungen:
{json.dumps(state.get("observations", []), ensure_ascii=False)[:26000]}

Bereits gelaufene Probes:
{state.get("ran_probes", [])}

Noch verfügbare Probes:
{json.dumps(available_probes, ensure_ascii=False)}

Probe-Metadaten:
{json.dumps(available_probe_metadata, ensure_ascii=False)[:12000]}

Target:
{target_name}

Runde: {state.get("round", 0)} von max {state.get("max_rounds", 2)}

Gib JSON zurück:
{{
  "hypotheses": [
    {{
      "title": "Hypothese",
      "confidence": 0.0,
      "evidence_for": ["..."],
      "evidence_against": ["..."],
      "next_probe_names": ["nur Namen aus der verfügbaren Probe-Liste"]
    }}
  ],
  "probes_to_run": ["nur Namen aus der verfügbaren Probe-Liste"],
  "need_more_evidence": true,
  "reason": "kurze Begründung"
}}

Regeln:
- Wähle maximal 3 Probes pro Runde.
- Wähle nur Probes aus der Liste.
- Wenn genug Evidenz vorhanden ist, setze need_more_evidence=false.
"""

    decision = llm_json(
        system,
        user,
        label=f"investigate_round_{state.get('round', 0)}",
        thread_id=state.get("thread_id"),
        required={
            "hypotheses": list,
            "probes_to_run": list,
            "need_more_evidence": bool,
            "reason": str,
        },
    )

    wanted = decision.get("probes_to_run", [])
    if not isinstance(wanted, list):
        wanted = []

    rule_wanted = state.get("facts", {}).get("rule_suggested_probes", [])
    if not isinstance(rule_wanted, list):
        rule_wanted = []

    combined: List[str] = []

    # Deterministische Signale zuerst: Regeln und offene Finding-Validierungen
    # sind reproduzierbarer als reine LLM-Auswahl.
    for p in rule_wanted + adaptive_wanted + wanted:
        if p in available_probes and p not in combined:
            combined.append(p)

    allowed = combined[:3]

    hypotheses = decision.get("hypotheses", [])
    if not isinstance(hypotheses, list):
        hypotheses = []

    need_more = bool(decision.get("need_more_evidence")) and bool(allowed)

    facts = dict(state.get("facts", {}))
    facts["last_investigator_reason"] = decision.get("reason", "")

    return {
        **state,
        "hypotheses": hypotheses,
        "proposed_probes": allowed,
        "need_more": need_more,
        "facts": facts,
    }


def run_probes_node(state: OCFixState) -> OCFixState:
    working_state = state
    ran = set(state.get("ran_probes", []))

    for name in state.get("proposed_probes", []):
        if name not in PROBES or name in ran:
            continue

        result = run_registered_probe(name, working_state)
        working_state = append_probe_result(working_state, name, result)
        working_state = validate_findings(working_state)
        ran.add(name)

    return {
        **working_state,
        "round": state.get("round", 0) + 1,
        "proposed_probes": [],
    }


def route_after_investigate(state: OCFixState) -> str:
    if state.get("need_more") and state.get("round", 0) < state.get("max_rounds", 2):
        return "run_probes"

    return "validate_findings"


def validate_findings_node(state: OCFixState) -> OCFixState:
    return validate_findings(state)


def synthesize_findings_node(state: OCFixState) -> OCFixState:
    return synthesize_findings(state)


def slugify(text: str) -> str:
    text = re.sub(r"[^a-zA-Z0-9äöüÄÖÜß._-]+", "-", text.strip()).strip("-").lower()
    return text[:70] or "diagnose"


def auto_index_rag_node(state: OCFixState) -> OCFixState:
    """v0.5.1: indexiere erzeugte Reports und Web-Cache nach einer Diagnose.

    Läuft nach build_report_node. Fehler beim Embedding sollen die Diagnose nicht kaputt machen;
    sie werden als Observation/Facts gespeichert und im CLI ausgegeben.
    """
    if not is_rag_auto_index_enabled(state):
        return state

    sources = rag_auto_index_sources(state)
    facts = dict(state.get("facts", {}))
    observations = list(state.get("observations", []))
    ran = list(state.get("ran_probes", []))

    try:
        result = rag_index_sources(
            sources,
            state=state,
            reset=False,
            limit=RAG_AUTO_INDEX_LIMIT,
        )
    except Exception as e:
        result = {
            "ok": False,
            "error": str(e),
            "sources": sources,
            "hint": f"Prüfe: ollama pull {EMBEDDING_MODEL} oder deaktiviere mit --no-rag-auto-index",
        }
    else:
        result = {"ok": True, **result}

    facts["rag_auto_index_result"] = result
    observations.append(
        {
            "name": "rag_auto_index",
            "enabled": True,
            "sources": sources,
            "result": result,
            "note": "v0.5.1: nach der Diagnose automatisch Reports/Web-Cache in den lokalen RAG-Index geschrieben.",
        }
    )
    if "rag_auto_index" not in ran:
        ran.append("rag_auto_index")

    report_json_path = state.get("report_json_path")
    if report_json_path:
        path = Path(str(report_json_path))
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data["rag_auto_index_result"] = result
                evidence_summary = data.get("evidence_summary")
                if isinstance(evidence_summary, dict):
                    evidence_summary["rag_auto_index_result"] = result
                path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
        except Exception:
            pass

    return {
        **state,
        "facts": facts,
        "observations": observations,
        "ran_probes": ran,
    }


def build_graph():
    builder = StateGraph(OCFixState)

    builder.add_node("collect_context", collect_context)
    builder.add_node("extract_signature", extract_signature_node)
    builder.add_node("collect_web_context", collect_web_context_node)
    builder.add_node("match_rules", match_rules_node)
    builder.add_node("retrieve_rag", retrieve_rag_node)
    builder.add_node("investigate", investigate_node)
    builder.add_node("run_probes", run_probes_node)
    builder.add_node("validate_findings", validate_findings_node)
    builder.add_node("synthesize_findings", synthesize_findings_node)
    builder.add_node("build_report", build_report_node)
    builder.add_node("auto_index_rag", auto_index_rag_node)

    builder.add_edge(START, "collect_context")
    builder.add_edge("collect_context", "extract_signature")
    builder.add_edge("extract_signature", "collect_web_context")
    builder.add_edge("collect_web_context", "retrieve_rag")
    builder.add_edge("retrieve_rag", "match_rules")
    builder.add_edge("match_rules", "investigate")

    builder.add_conditional_edges(
        "investigate",
        route_after_investigate,
        {
            "run_probes": "run_probes",
            "validate_findings": "validate_findings",
        },
    )

    builder.add_edge("run_probes", "investigate")
    builder.add_edge("validate_findings", "synthesize_findings")
    builder.add_edge("synthesize_findings", "build_report")
    builder.add_edge("build_report", "auto_index_rag")
    builder.add_edge("auto_index_rag", END)

    return builder
