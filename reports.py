from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any, Dict, List

from langchain_core.messages import HumanMessage, SystemMessage

from actions import fix_plan_id
from common import (
    cap,
    is_rag_auto_index_enabled,
    is_rag_enabled,
    is_web_enabled,
    openclaw_state_dirs,
    rag_auto_index_sources,
    redact,
    slugify,
    trace_event,
)
from config import (
    EMBED_KEEP_ALIVE,
    EMBED_TIMEOUT_SECONDS,
    EMBEDDING_MODEL,
    LLM_NUM_CTX,
    OCFIX_EMBEDDINGS_PROVIDER,
    OLLAMA_BASE_URL,
    RAG_DB_PATH,
    RAG_FAISS_DIR,
    RAG_KEYWORD_WEIGHT,
    RAG_SEARCH_MODE,
    RAG_SEMANTIC_WEIGHT,
    RAG_TOP_K,
    REPORT_DIR,
    REPORT_MAX_EVIDENCE_CHARS,
    REPORT_MAX_PROMPT_CHARS,
    WEB_MAX_CHANGELOG_RELEVANT_LINES,
    WEB_MAX_COMMENT_ISSUES,
    WEB_MAX_COMMENTS_PER_ISSUE,
    WEB_MAX_DOCS_PAGE_CHARS,
    WEB_MAX_DOCS_PAGES,
    WEB_MAX_DOCS_QUERIES,
    WEB_MAX_ISSUE_QUERIES,
    WEB_MAX_ISSUES,
    WEB_MAX_PR_DETAILS,
    WEB_MAX_PR_FILES,
    WEB_MAX_PR_QUERIES,
    WEB_MAX_PRS,
)
from fix_plan import build_fix_plan
from fix_plan import is_media_image_context, is_npm_context, matched_rules_from_state
from findings import compact_findings
from llm import make_llm, response_text
from ocfix_types import DiagnosisResult, EvidenceItem, FixPlan, OCFixState
from rag.index import normalize_ollama_base_url, normalize_rag_vector_backend, rag_faiss_index_exists, rag_stats


def find_related_reports(problem: str, limit: int = 4) -> List[Dict[str, str]]:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    terms = [t.lower() for t in re.findall(r"[A-Za-z0-9_.@/-]{5,}", problem)]

    scored = []

    for p in REPORT_DIR.glob("*.md"):
        try:
            text = p.read_text(errors="replace")
        except Exception:
            continue

        score = sum(text.lower().count(t) for t in terms)

        if score > 0:
            scored.append((score, p, text[:4000]))

    scored.sort(key=lambda x: x[0], reverse=True)

    return [{"path": str(p), "score": str(score), "excerpt": cap(text, 4000)} for score, p, text in scored[:limit]]


def compact_cmd_result(r: Dict[str, Any], max_text: int = 1200) -> Dict[str, Any]:
    return {
        "cmd": r.get("cmd"),
        "cwd": r.get("cwd"),
        "returncode": r.get("returncode"),
        "error": r.get("error"),
        "stdout": cap(r.get("stdout", ""), max_text),
        "stderr": cap(r.get("stderr", ""), max_text),
    }


def compact_observation(obs: Dict[str, Any]) -> Dict[str, Any]:
    name = obs.get("name")

    if name == "rag_context":
        search = obs.get("search", {}) or {}
        return {
            "name": name,
            "enabled": obs.get("enabled"),
            "query": cap(obs.get("query", ""), 2000),
            "index_stats": obs.get("index_stats"),
            "search_ok": search.get("ok"),
            "mode": search.get("mode"),
            "requested_mode": search.get("requested_mode"),
            "vector_backend_requested": search.get("vector_backend_requested"),
            "vector_backend_used": search.get("vector_backend_used"),
            "faiss": search.get("faiss"),
            "semantic_available": search.get("semantic_available"),
            "semantic_error": search.get("semantic_error"),
            "weights": search.get("weights"),
            "keyword_terms": search.get("keyword_terms"),
            "error": search.get("error"),
            "hint": search.get("hint"),
            "total_chunks_scored": search.get("total_chunks_scored"),
            "total_results_after_filter": search.get("total_results_after_filter"),
            "results": search.get("results", [])[:RAG_TOP_K],
        }

    if name == "rag_auto_index":
        result = obs.get("result", {}) or {}
        return {
            "name": name,
            "enabled": obs.get("enabled"),
            "sources": obs.get("sources", []),
            "ok": result.get("ok"),
            "indexed_documents": result.get("indexed_documents"),
            "skipped_unchanged": result.get("skipped_unchanged"),
            "chunks_indexed": result.get("chunks_indexed"),
            "errors": result.get("errors", [])[:5],
            "final_stats": result.get("final_stats"),
            "hint": result.get("hint"),
            "note": obs.get("note"),
        }

    if name == "versions":
        return {
            "name": name,
            "results": [compact_cmd_result(r, 500) for r in obs.get("results", []) if isinstance(r, dict)],
        }

    if name == "rules":
        return {
            "name": name,
            "matched_rules": obs.get("matched_rules", []),
            "rules_loaded": obs.get("rules_loaded", []),
        }

    if name == "openclaw_github_releases":
        return {
            "name": name,
            "enabled": obs.get("enabled"),
            "repo": obs.get("repo"),
            "source": obs.get("source"),
            "ok": obs.get("ok"),
            "status": obs.get("status"),
            "cache_hit": obs.get("cache_hit"),
            "fetched_at": obs.get("fetched_at"),
            "error": obs.get("error"),
            "releases": obs.get("releases", [])[:8],
            "skipped": obs.get("skipped"),
        }

    if name == "openclaw_github_issues":
        return {
            "name": name,
            "enabled": obs.get("enabled"),
            "repo": obs.get("repo"),
            "queries": obs.get("queries", []),
            "searches": [
                {
                    "query": search.get("query"),
                    "source": search.get("source"),
                    "ok": search.get("ok"),
                    "status": search.get("status"),
                    "cache_hit": search.get("cache_hit"),
                    "fetched_at": search.get("fetched_at"),
                    "error": search.get("error"),
                    "total_count": search.get("total_count"),
                    "incomplete_results": search.get("incomplete_results"),
                    "items": search.get("items", [])[:WEB_MAX_ISSUES],
                }
                for search in obs.get("searches", [])[:WEB_MAX_ISSUE_QUERIES]
                if isinstance(search, dict)
            ],
            "skipped": obs.get("skipped"),
            "note": obs.get("note"),
        }

    if name == "openclaw_github_issue_comments":
        return {
            "name": name,
            "enabled": obs.get("enabled"),
            "repo": obs.get("repo"),
            "issue_numbers": obs.get("issue_numbers", []),
            "comments_by_issue": [
                {
                    "issue_number": item.get("issue_number"),
                    "source": item.get("source"),
                    "ok": item.get("ok"),
                    "status": item.get("status"),
                    "cache_hit": item.get("cache_hit"),
                    "fetched_at": item.get("fetched_at"),
                    "error": item.get("error"),
                    "comments": item.get("comments", [])[:WEB_MAX_COMMENTS_PER_ISSUE],
                }
                for item in obs.get("comments_by_issue", [])[:WEB_MAX_COMMENT_ISSUES]
                if isinstance(item, dict)
            ],
            "skipped": obs.get("skipped"),
            "note": obs.get("note"),
        }

    if name == "openclaw_github_prs":
        return {
            "name": name,
            "enabled": obs.get("enabled"),
            "repo": obs.get("repo"),
            "queries": obs.get("queries", []),
            "searches": [
                {
                    "query": search.get("query"),
                    "source": search.get("source"),
                    "ok": search.get("ok"),
                    "status": search.get("status"),
                    "cache_hit": search.get("cache_hit"),
                    "fetched_at": search.get("fetched_at"),
                    "error": search.get("error"),
                    "total_count": search.get("total_count"),
                    "incomplete_results": search.get("incomplete_results"),
                    "items": search.get("items", [])[:WEB_MAX_PRS],
                }
                for search in obs.get("searches", [])[:WEB_MAX_PR_QUERIES]
                if isinstance(search, dict)
            ],
            "skipped": obs.get("skipped"),
            "note": obs.get("note"),
        }

    if name == "openclaw_github_pr_details":
        return {
            "name": name,
            "enabled": obs.get("enabled"),
            "repo": obs.get("repo"),
            "pr_numbers": obs.get("pr_numbers", []),
            "prs": [
                {
                    "number": item.get("number"),
                    "details_source": item.get("details_source"),
                    "files_source": item.get("files_source"),
                    "details_ok": item.get("details_ok"),
                    "details_status": item.get("details_status"),
                    "details_cache_hit": item.get("details_cache_hit"),
                    "details_error": item.get("details_error"),
                    "files_ok": item.get("files_ok"),
                    "files_status": item.get("files_status"),
                    "files_cache_hit": item.get("files_cache_hit"),
                    "files_error": item.get("files_error"),
                    "details": item.get("details"),
                    "files": item.get("files", [])[:WEB_MAX_PR_FILES],
                }
                for item in obs.get("prs", [])[:WEB_MAX_PR_DETAILS]
                if isinstance(item, dict)
            ],
            "skipped": obs.get("skipped"),
            "note": obs.get("note"),
        }

    if name == "openclaw_docs_search":
        return {
            "name": name,
            "enabled": obs.get("enabled"),
            "queries": obs.get("queries", []),
            "searches": [
                {
                    "query": search.get("query"),
                    "hits": search.get("hits", [])[:12],
                    "cmd_result": search.get("cmd_result"),
                    "note": search.get("note"),
                }
                for search in obs.get("searches", [])[:WEB_MAX_DOCS_QUERIES]
                if isinstance(search, dict)
            ],
            "skipped": obs.get("skipped"),
            "note": obs.get("note"),
        }

    if name == "openclaw_docs_pages":
        return {
            "name": name,
            "enabled": obs.get("enabled"),
            "urls": obs.get("urls", []),
            "terms": obs.get("terms", []),
            "pages": [
                {
                    "requested_url": page.get("requested_url"),
                    "source": page.get("source"),
                    "ok": page.get("ok"),
                    "status": page.get("status"),
                    "cache_hit": page.get("cache_hit"),
                    "fetched_at": page.get("fetched_at"),
                    "error": page.get("error"),
                    "content_type": page.get("content_type"),
                    "title": page.get("title"),
                    "content_excerpt": cap(page.get("content_excerpt", ""), WEB_MAX_DOCS_PAGE_CHARS),
                    "relevant_excerpts": page.get("relevant_excerpts", [])[:8],
                }
                for page in obs.get("pages", [])[:WEB_MAX_DOCS_PAGES]
                if isinstance(page, dict)
            ],
            "skipped": obs.get("skipped"),
            "note": obs.get("note"),
        }

    if name == "openclaw_changelog_slice":
        return {
            "name": name,
            "enabled": obs.get("enabled"),
            "repo": obs.get("repo"),
            "source": obs.get("source"),
            "ok": obs.get("ok"),
            "status": obs.get("status"),
            "cache_hit": obs.get("cache_hit"),
            "fetched_at": obs.get("fetched_at"),
            "error": obs.get("error"),
            "installed_versions": obs.get("installed_versions", []),
            "terms": obs.get("terms", []),
            "top_version_headings": obs.get("top_version_headings", [])[:25],
            "slice": obs.get("slice", {}),
            "relevant_lines": obs.get("relevant_lines", [])[:WEB_MAX_CHANGELOG_RELEVANT_LINES],
            "total_chars": obs.get("total_chars"),
            "skipped": obs.get("skipped"),
        }

    if name == "openclaw_upstream_relevance":
        return {
            "name": name,
            "enabled": obs.get("enabled"),
            "upstream_observation_names": obs.get("upstream_observation_names", []),
            "input_truncated_at_chars": obs.get("input_truncated_at_chars"),
            "evaluation": obs.get("evaluation", {}),
            "skipped": obs.get("skipped"),
        }

    if name == "openclaw_registry_versions":
        return {
            "name": name,
            "enabled": obs.get("enabled"),
            "package": obs.get("package"),
            "source": obs.get("source"),
            "ok": obs.get("ok"),
            "status": obs.get("status"),
            "cache_hit": obs.get("cache_hit"),
            "fetched_at": obs.get("fetched_at"),
            "error": obs.get("error"),
            "installed_versions": obs.get("installed_versions", []),
            "dist_tags": obs.get("dist_tags", {}),
            "selected_versions": obs.get("selected_versions", {}),
            "publish_times": obs.get("publish_times", {}),
            "total_versions_seen": obs.get("total_versions_seen"),
            "skipped": obs.get("skipped"),
        }

    if name == "npm_package":
        package_json = obs.get("package_json", "")
        return {
            "name": name,
            "openclaw_dir": obs.get("openclaw_dir"),
            "package_json_contains_matrix_js_sdk": "matrix-js-sdk" in package_json,
            "package_json_excerpt": cap(package_json, 2500),
            "npm_ls_openclaw": compact_cmd_result(obs.get("npm_ls_openclaw", {}), 1500),
        }

    if name == "package_dependency_check":
        return {
            "name": name,
            "package": obs.get("package"),
            "openclaw_dir": obs.get("openclaw_dir"),
            "package_name": obs.get("package_name"),
            "package_version": obs.get("package_version"),
            "found_dependency_entries": obs.get("found_dependency_entries"),
            "grep": compact_cmd_result(obs.get("grep", {}), 1500) if obs.get("grep") else None,
        }

    if name == "node_module_resolution":
        return {
            "name": name,
            "package": obs.get("package"),
            "openclaw_dir": obs.get("openclaw_dir"),
            "physical_path": obs.get("physical_path"),
            "results": [compact_cmd_result(r, 1500) for r in obs.get("results", []) if isinstance(r, dict)],
            "import_from_openclaw_dir": compact_cmd_result(
                obs.get("import_from_openclaw_dir", {}),
                2500,
            ),
        }

    if name == "local_search":
        return {
            "name": name,
            "terms": obs.get("terms"),
            "scanned_files": obs.get("scanned_files"),
            "hits": obs.get("hits", [])[:12],
        }

    if name == "processes":
        return {
            "name": name,
            "interesting_processes": obs.get("interesting_processes", [])[:30],
            "env_subsets": obs.get("env_subsets", [])[:8],
        }

    if name == "services":
        return {
            "name": name,
            "results": [compact_cmd_result(r, 2000) for r in obs.get("results", []) if isinstance(r, dict)],
        }

    if name == "configs":
        return {
            "name": name,
            "files": [
                {
                    "path": f.get("path"),
                    "content_excerpt": cap(f.get("content", ""), 1800),
                }
                for f in obs.get("files", [])[:8]
                if isinstance(f, dict)
            ],
        }

    if name == "openclaw_media_image_config":
        return {
            "name": name,
            "overall_status": obs.get("overall_status"),
            "files": [
                {
                    "path": f.get("path"),
                    "exists": f.get("exists"),
                    "parse_ok": f.get("parse_ok"),
                    "status": f.get("status"),
                    "missing_paths": f.get("missing_paths", []),
                    "tools_media_image_present": f.get("tools_media_image_present"),
                    "enabled": f.get("enabled"),
                    "timeout_seconds": f.get("timeout_seconds"),
                    "max_chars": f.get("max_chars"),
                    "max_bytes": f.get("max_bytes"),
                    "models": f.get("models", []),
                    "agents_default_image_model_present": f.get("agents_default_image_model_present"),
                    "agents_default_image_model": f.get("agents_default_image_model"),
                }
                for f in obs.get("files", [])[:8]
                if isinstance(f, dict)
            ],
        }

    if name == "recent_sessions":
        return {
            "name": name,
            "files": [
                {
                    "path": f.get("path"),
                    "tail_excerpt": cap(f.get("tail", ""), 1800),
                }
                for f in obs.get("files", [])[:3]
                if isinstance(f, dict)
            ],
        }

    return {
        "name": name,
        "summary": cap(json.dumps(obs, ensure_ascii=False, default=str), 2500),
    }


def evidence_source_for_observation(name: str) -> str:
    if name == "rules":
        return "rules"
    if name == "rag_context":
        return "local_rag"
    if name.startswith("openclaw_"):
        return "web" if any(term in name for term in ["github", "registry", "docs", "changelog", "upstream"]) else "local"
    if name == "rag_auto_index":
        return "local_rag"
    return "local_probe"


def confidence_impact_for_observation(name: str) -> str:
    if name in {"rules", "node_module_resolution", "package_dependency_check", "recent_sessions"}:
        return "high"
    if name in {"rag_context", "local_search", "npm_package", "configs", "openclaw_media_image_config"}:
        return "medium"
    return "low"


def build_evidence_items(state: OCFixState, *, timestamp: str | None = None) -> List[EvidenceItem]:
    created_at = timestamp or dt.datetime.now().isoformat(timespec="seconds")
    items: List[EvidenceItem] = []

    for index, observation in enumerate(
        [obs for obs in state.get("observations", []) if isinstance(obs, dict)],
        start=1,
    ):
        name = str(observation.get("name") or f"observation-{index}")
        compact = compact_observation(observation)
        excerpt = cap(json.dumps(compact, ensure_ascii=False, default=str), 2200)
        items.append(
            {
                "id": f"ev-{index:03d}",
                "source": evidence_source_for_observation(name),
                "probe": name,
                "excerpt": excerpt,
                "timestamp": created_at,
                "confidence_impact": confidence_impact_for_observation(name),
            }
        )

    return items


def build_source_quality(evidence_items: List[EvidenceItem]) -> Dict[str, Any]:
    counts = {
        "local_evidence": 0,
        "rule_evidence": 0,
        "rag_historical_context": 0,
        "web_upstream_context": 0,
        "other": 0,
    }
    evidence_ids_by_class: Dict[str, List[str]] = {key: [] for key in counts}

    for item in evidence_items:
        source = str(item.get("source") or "")
        if source == "rules":
            key = "rule_evidence"
        elif source == "local_rag":
            key = "rag_historical_context"
        elif source == "web":
            key = "web_upstream_context"
        elif source in {"local", "local_probe"}:
            key = "local_evidence"
        else:
            key = "other"

        counts[key] += 1
        if item.get("id"):
            evidence_ids_by_class[key].append(str(item["id"]))

    return {
        "schema_version": "ocfix.source_quality.v1",
        "counts": counts,
        "evidence_ids_by_class": evidence_ids_by_class,
        "notes": [
            "local_evidence and rule_evidence can support current-run findings.",
            "rag_historical_context and web_upstream_context are context, not proof of local state.",
        ],
    }


def build_report_sections(state: OCFixState, evidence_items: List[EvidenceItem]) -> Dict[str, Any]:
    facts = state.get("facts", {}) or {}
    findings = compact_findings(state)
    local_evidence_sources = {"local", "local_probe", "rules"}
    upstream_source_types = {"web", "rag"}

    return {
        "schema_version": "ocfix.report_sections.v1",
        "local_facts": [
            {
                "id": item.get("id"),
                "probe": item.get("probe"),
                "confidence_impact": item.get("confidence_impact"),
            }
            for item in evidence_items
            if item.get("source") in local_evidence_sources
        ],
        "upstream_findings": [
            finding
            for finding in findings
            if finding.get("source_type") in upstream_source_types
        ],
        "local_validation": [
            {
                "id": finding.get("id"),
                "claim_type": finding.get("claim_type"),
                "local_validation": finding.get("local_validation"),
                "claim": cap(str(finding.get("claim") or ""), 600),
            }
            for finding in findings
            if finding.get("local_validation") in {"confirmed", "contradicted", "not_checked"}
        ],
        "synthesis": facts.get("synthesis", {}),
        "fix_candidates": facts.get("fix_candidates", []),
    }


def build_diagnosis_result(state: OCFixState, evidence_items: List[EvidenceItem], fix_plan: FixPlan) -> DiagnosisResult:
    matched_rules = matched_rules_from_state(state)
    matched_rule_ids = [str(rule.get("id")) for rule in matched_rules if rule.get("id")]
    signature = state.get("signature", {}) if isinstance(state.get("signature"), dict) else {}
    facts = state.get("facts", {}) or {}
    synthesis = facts.get("synthesis", {}) if isinstance(facts.get("synthesis"), dict) else {}
    root_cause_candidates = synthesis.get("root_cause_candidates", [])
    if not isinstance(root_cause_candidates, list):
        root_cause_candidates = []
    summary = str(signature.get("summary") or state.get("user_problem", "OCFix diagnosis"))

    if root_cause_candidates and isinstance(root_cause_candidates[0], dict):
        top_cause = root_cause_candidates[0]
        root_cause = str(top_cause.get("summary") or top_cause.get("title") or "Synthesized root cause candidate")
        try:
            confidence = float(top_cause.get("confidence", synthesis.get("confidence", 0.55)))
        except (TypeError, ValueError):
            confidence = 0.55
        confidence = max(0.0, min(1.0, confidence))
    elif matched_rules:
        root_cause = str(matched_rules[0].get("title") or matched_rules[0].get("id") or "Matched diagnostic rule")
        confidence = 0.78
    elif evidence_items:
        root_cause = "No rule-backed root cause yet; use collected evidence for manual review."
        confidence = 0.45
    else:
        root_cause = "Insufficient evidence collected."
        confidence = 0.15

    synthesis_missing = synthesis.get("missing_evidence", [])
    missing_evidence: List[str] = [str(item) for item in synthesis_missing if item] if isinstance(synthesis_missing, list) else []
    ran = set(state.get("ran_probes", []) or [])
    if is_media_image_context(state, matched_rules):
        if "openclaw_media_image_config" not in ran:
            missing_evidence.append("openclaw_media_image_config probe has not run")
    elif is_npm_context(state, matched_rules):
        if "node_module_resolution" not in ran:
            missing_evidence.append("node_module_resolution probe has not run")
        if "package_dependency_check" not in ran:
            missing_evidence.append("package_dependency_check probe has not run")
    if not matched_rules and not root_cause_candidates:
        missing_evidence.append("no diagnostic rule matched")

    return {
        "schema_version": "ocfix.diagnosis_result.v1",
        "summary": summary,
        "root_cause": root_cause,
        "confidence": confidence,
        "evidence_ids": [item["id"] for item in evidence_items],
        "missing_evidence": list(dict.fromkeys(missing_evidence)),
        "fix_plan_id": fix_plan_id(fix_plan),
        "matched_rule_ids": matched_rule_ids,
    }


def build_report_json(
    state: OCFixState,
    *,
    evidence_summary: Dict[str, Any],
    evidence_items: List[EvidenceItem],
    diagnosis_result: DiagnosisResult,
    fix_plan: FixPlan,
    prompt_info: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    source_quality = build_source_quality(evidence_items)
    report_sections = build_report_sections(state, evidence_items)
    return {
        "schema_version": "ocfix.report.v1",
        "thread_id": state.get("thread_id"),
        "user_problem": state.get("user_problem"),
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "diagnosis": diagnosis_result,
        "source_quality": source_quality,
        "report_sections": report_sections,
        "findings": compact_findings(state),
        "synthesis": (state.get("facts", {}) or {}).get("synthesis", {}),
        "fix_candidates": (state.get("facts", {}) or {}).get("fix_candidates", []),
        "evidence": evidence_items,
        "fix_plan": fix_plan,
        "evidence_summary": evidence_summary,
        "prompt": prompt_info or {},
    }


def build_evidence_summary(state: OCFixState) -> Dict[str, Any]:
    observations = [obs for obs in state.get("observations", []) if isinstance(obs, dict)]

    observation_names = [obs.get("name") for obs in observations]

    compact_observations = [compact_observation(obs) for obs in observations]

    facts = state.get("facts", {}) or {}
    evidence_items = state.get("evidence_items", [])
    diagnosis_result = state.get("diagnosis_result", {})
    report_sections = build_report_sections(state, evidence_items)

    return {
        "thread_id": state.get("thread_id"),
        "round": state.get("round"),
        "openclaw_profiles": state.get("openclaw_profiles", []),
        "openclaw_state_dirs": state.get("openclaw_state_dirs", []),
        "resolved_openclaw_state_dirs": [str(p) for p in openclaw_state_dirs(state)],
        "enable_web": is_web_enabled(state),
        "enable_rag": is_rag_enabled(state),
        "rag_auto_index": is_rag_auto_index_enabled(state),
        "rag_auto_index_sources": rag_auto_index_sources(state),
        "rag_auto_index_result": facts.get("rag_auto_index_result"),
        "rag_stats": rag_stats()
        if RAG_DB_PATH.exists()
        else {"db_path": str(RAG_DB_PATH), "documents": 0, "chunks": 0},
        "ran_probes": state.get("ran_probes", []),
        "observation_names": observation_names,
        "matched_rules": facts.get("matched_rules", []),
        "report_sections": report_sections,
        "findings": compact_findings(state),
        "synthesis": facts.get("synthesis", {}),
        "fix_candidates": facts.get("fix_candidates", []),
        "fix_plan": state.get("fix_plan", {}),
        "diagnosis_result": diagnosis_result,
        "evidence_items": [
            {
                "id": item.get("id"),
                "source": item.get("source"),
                "probe": item.get("probe"),
                "confidence_impact": item.get("confidence_impact"),
                "excerpt": cap(item.get("excerpt", ""), 1200),
            }
            for item in evidence_items
            if isinstance(item, dict)
        ],
        "source_quality": build_source_quality(evidence_items),
        "rule_suggested_probes": facts.get("rule_suggested_probes", []),
        "last_investigator_reason": facts.get("last_investigator_reason"),
        "signature": state.get("signature", {}),
        "hypotheses": state.get("hypotheses", []),
        "observations": compact_observations,
        "related_reports": [
            {
                "path": r.get("path"),
                "score": r.get("score"),
            }
            for r in facts.get("related_reports", [])[:4]
            if isinstance(r, dict)
        ],
    }


def build_report_prompt(state: OCFixState, evidence_summary: Dict[str, Any]) -> Dict[str, Any]:
    evidence_raw = json.dumps(evidence_summary, ensure_ascii=False, default=str)
    evidence_capped = cap(evidence_raw, REPORT_MAX_EVIDENCE_CHARS)

    user = f"""
User-Problem:
{state["user_problem"]}

Kompakte, maschinell erzeugte Evidenz-Zusammenfassung:
{evidence_capped}

Erstelle Markdown mit diesen Abschnitten:

# Diagnose
## Kurzfazit
## Reproduzierbarkeit
## Gematchte Diagnose-Regeln
## Ausgeführte Probes
## Lokale Fakten
## Upstream-Findings
## Validierung gegen lokale Fakten
## Synthese
## Wahrscheinlichste Ursache
## Unsichere Punkte
## Empfohlene nächste read-only Checks
## Fix-Kandidaten
## Fix-Plan, noch nicht ausführen
## Risiko
## Verifikation nach Fix
## Kandidat für neue Diagnose-Regel

Regeln:
- Nutze die kompakte Evidenz-Zusammenfassung als Hauptquelle.
- Nutze report_sections als bevorzugte strukturierte Quelle fuer lokale Fakten, Upstream-Findings, Validierung, Synthese und Fix-Kandidaten.
- Referenziere konkrete Evidence-IDs aus evidence_items fuer Hauptbefunde, wenn sie vorhanden sind.
- Nenne matched_rules ausdrücklich, auch wenn sie leer sind.
- Nenne ran_probes ausdrücklich.
- Unterscheide streng zwischen tatsächlich ausgeführten Probes und vorgeschlagenen nächsten Checks.
- Behaupte nur dann, dass ein Check bestätigt wurde, wenn er in ran_probes oder observations enthalten ist.
- related_reports sind nur historische Hinweise, keine frische Evidenz.
- Wenn node_module_resolution, package_dependency_check oder processes gelaufen sind, fasse deren konkrete Ergebnisse zusammen.
- Wenn rag_context gelaufen ist, fasse Hybrid-RAG-Treffer unter "RAG-Kontext" zusammen. Unterscheide semantische Treffer von Keyword-/Fehlermeldungs-Treffern und markiere sie als historische Hinweise.
- RAG-Auto-Index läuft nach der Report-Erstellung; im Report selbst ist höchstens sichtbar, ob er geplant/aktiviert ist.
- Wenn openclaw_github_releases, openclaw_registry_versions, openclaw_changelog_slice, openclaw_github_issues, openclaw_github_issue_comments, openclaw_github_prs, openclaw_github_pr_details, openclaw_docs_search, openclaw_docs_pages oder openclaw_upstream_relevance gelaufen sind, fasse deren konkrete Ergebnisse unter "Upstream-Recherche" zusammen.
- Behandle Upstream-Recherche als Hinweis auf bekannte/behobene Probleme, nicht als Ersatz für lokale Evidenz.
- Behandle `source_type=rag` Findings als historische Hinweise, nicht als frische lokale Evidenz.
- Nutze source_quality, um lokale Evidenz, Regel-Evidenz, historische RAG-Hinweise und Web-/Upstream-Kontext klar zu trennen.
- OpenClaw Docs-Suche liefert nur Trefferlisten/Snippets; openclaw_docs_pages enthält dagegen abgerufene Vollseiten-Auszüge von docs.openclaw.ai.
- Changelog-Slices zeigen Einträge oberhalb/seit der installierten Version, falls diese im CHANGELOG gefunden wurde; sonst nur einen Top-Auszug.
- PR-Details enthalten Metadaten und geänderte Dateien/Patch-Auszüge, nicht zwingend den vollständigen Diff.
- openclaw_upstream_relevance ist eine maschinenlesbare Bewertung der bereits geladenen Upstream-Quellen. Stelle diese Bewertung klar als Einschätzung dar, nicht als Beweis.
- Wenn eine Probe nicht gelaufen ist, sage klar, dass sie nicht gelaufen ist.
- Fix-Befehle nur als Vorschlag markieren.
- Keine Secrets ausgeben.
- Wenn die Evidenz-Zusammenfassung abgeschnitten wurde, erwähne das unter "Unsichere Punkte".
"""

    if len(user) > REPORT_MAX_PROMPT_CHARS:
        overflow = len(user) - REPORT_MAX_PROMPT_CHARS
        trimmed_evidence_limit = max(8000, REPORT_MAX_EVIDENCE_CHARS - overflow - 2000)
        evidence_capped = cap(evidence_raw, trimmed_evidence_limit)
        user = user.replace(
            cap(evidence_raw, REPORT_MAX_EVIDENCE_CHARS),
            evidence_capped,
            1,
        )

    return {
        "user": user,
        "evidence_chars_raw": len(evidence_raw),
        "evidence_chars_sent": len(evidence_capped),
        "prompt_chars_sent": len(user),
        "evidence_was_truncated": len(evidence_capped) < len(evidence_raw),
        "report_max_evidence_chars": REPORT_MAX_EVIDENCE_CHARS,
        "report_max_prompt_chars": REPORT_MAX_PROMPT_CHARS,
    }


def prompt_info_for_debug(prompt_info: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in prompt_info.items() if key != "user"}


def build_debug_preamble(
    state: OCFixState,
    *,
    fix_plan: FixPlan,
    diagnosis_result: DiagnosisResult,
    prompt_info: Dict[str, Any],
) -> str:
    facts = state.get("facts", {}) or {}
    debug_summary = {
        "openclaw_profiles": state.get("openclaw_profiles", []),
        "openclaw_state_dirs": [str(p) for p in openclaw_state_dirs(state)],
        "web_enabled": is_web_enabled(state),
        "rag_enabled": is_rag_enabled(state),
        "rag_auto_index_enabled": is_rag_auto_index_enabled(state),
        "rag_auto_index_sources": rag_auto_index_sources(state),
        "rag": {
            "search_mode": RAG_SEARCH_MODE,
            "vector_backend": normalize_rag_vector_backend(),
            "faiss_dir": str(RAG_FAISS_DIR),
            "faiss_index_exists": rag_faiss_index_exists(),
            "stats": rag_stats() if RAG_DB_PATH.exists() else {"db_path": str(RAG_DB_PATH), "documents": 0, "chunks": 0},
            "weights": {"semantic": RAG_SEMANTIC_WEIGHT, "keyword": RAG_KEYWORD_WEIGHT},
        },
        "embedding_client": {
            "type": "minimal_ollama_api_embed",
            "model": EMBEDDING_MODEL,
            "base_url": normalize_ollama_base_url(OLLAMA_BASE_URL) or "http://127.0.0.1:11434",
            "timeout_seconds": EMBED_TIMEOUT_SECONDS,
            "keep_alive": EMBED_KEEP_ALIVE,
            "provider": OCFIX_EMBEDDINGS_PROVIDER,
        },
        "llm_prompt_budget": {"num_ctx": LLM_NUM_CTX, **prompt_info_for_debug(prompt_info)},
        "ran_probes": state.get("ran_probes", []),
        "matched_rule_ids": [rule.get("id") for rule in facts.get("matched_rules", []) if isinstance(rule, dict)],
        "diagnosis": diagnosis_result,
        "fix_plan_summary": {
            "risk_level": fix_plan.get("risk_level"),
            "requires_approval": fix_plan.get("requires_approval"),
            "steps": len(fix_plan.get("steps", [])),
            "verification": len(fix_plan.get("verification", [])),
        },
        "finding_count": len(compact_findings(state)),
        "fix_candidate_count": len(facts.get("fix_candidates", []) if isinstance(facts.get("fix_candidates"), list) else []),
        "observation_names": [obs.get("name") for obs in state.get("observations", []) if isinstance(obs, dict)],
        "machine_readable_details": "Full evidence, findings, synthesis and prompt are stored in the JSON report.",
    }

    return f"""# OCFix Debug Summary

{json.dumps(debug_summary, ensure_ascii=False, indent=2, default=str)}

---

"""


def build_report_node(state: OCFixState) -> OCFixState:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    fix_plan = state.get("fix_plan") or build_fix_plan(state)
    evidence_items = state.get("evidence_items") or build_evidence_items(state)
    diagnosis_result = state.get("diagnosis_result") or build_diagnosis_result(state, evidence_items, fix_plan)
    state_with_plan: OCFixState = {
        **state,
        "fix_plan": fix_plan,
        "evidence_items": evidence_items,
        "diagnosis_result": diagnosis_result,
    }

    system = """
Du bist ein nüchterner Diagnose-Reporter.
Schreibe einen praktischen Markdown-Report auf Deutsch.
Trenne Befund, Hypothese, sichere Checks, Fix-Vorschlag, Freigabe und Verifikation.
Stelle keine riskanten Befehle so dar, als wären sie bereits ausgeführt worden.
"""

    evidence_summary = build_evidence_summary(state_with_plan)
    prompt_info = build_report_prompt(state_with_plan, evidence_summary)
    user = prompt_info["user"]

    llm = make_llm()

    trace_event(
        state_with_plan.get("thread_id"),
        "llm_request",
        {
            "label": "build_report",
            "system": system,
            "user": user,
        },
    )

    report = response_text(
        llm.invoke(
            [
                SystemMessage(content=system),
                HumanMessage(content=user),
            ]
        )
    )

    trace_event(
        state_with_plan.get("thread_id"),
        "llm_response",
        {
            "label": "build_report",
            "raw_response": report,
        },
    )

    report = redact(report)

    debug_preamble = build_debug_preamble(
        state_with_plan,
        fix_plan=fix_plan,
        diagnosis_result=diagnosis_result,
        prompt_info=prompt_info,
    )

    report = debug_preamble + report

    now = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    title = None

    if isinstance(state_with_plan.get("signature"), dict):
        title = state_with_plan["signature"].get("summary")

    slug = slugify(title or state_with_plan["user_problem"])
    path = REPORT_DIR / f"{now}-{slug}.md"
    report_json_path = REPORT_DIR / f"{now}-{slug}.report.json"
    fix_plan_path = REPORT_DIR / f"{now}-{slug}.fix-plan.json"
    report_json = build_report_json(
        state_with_plan,
        evidence_summary=evidence_summary,
        evidence_items=evidence_items,
        diagnosis_result=diagnosis_result,
        fix_plan=fix_plan,
        prompt_info=prompt_info,
    )
    path.write_text(report, encoding="utf-8")
    report_json_path.write_text(
        json.dumps(report_json, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    fix_plan_path.write_text(json.dumps(fix_plan, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")

    return {
        **state_with_plan,
        "report": report,
        "report_path": str(path),
        "report_json_path": str(report_json_path),
        "fix_plan_path": str(fix_plan_path),
    }
