from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List

from findings import add_finding
from ocfix_types import Finding, OCFixState

CONFIG_KEY_RE = re.compile(r"\b(?:tools|agents|models|gateway|commands)(?:\.[A-Za-z_][A-Za-z0-9_-]*)+\b")


def unique(items: Iterable[str]) -> List[str]:
    result: List[str] = []
    for item in items:
        item = str(item or "").strip()
        if item and item not in result:
            result.append(item)
    return result


def config_keys_from_text(text: str) -> List[str]:
    return unique(CONFIG_KEY_RE.findall(text or ""))[:12]


def text_contains_any(text: str, terms: Iterable[str]) -> bool:
    low = (text or "").lower()
    return any(term.lower() in low for term in terms)


def finding(
    *,
    source_name: str,
    claim_type: str,
    claim: str,
    source_type: str = "web",
    confidence: float = 0.55,
    evidence_refs: List[str] | None = None,
    local_validation: str = "not_checked",
    risk_level: str = "low",
    recommended_next_probe_names: List[str] | None = None,
) -> Finding:
    return {
        "source_type": source_type,
        "source_name": source_name,
        "claim_type": claim_type,
        "claim": claim,
        "confidence": confidence,
        "evidence_refs": evidence_refs or [],
        "local_validation": local_validation,
        "risk_level": risk_level,
        "recommended_next_probe_names": recommended_next_probe_names or [],
    }


def findings_from_docs_search(obs: Dict[str, Any]) -> List[Finding]:
    result: List[Finding] = []
    for search in obs.get("searches", []) or []:
        if not isinstance(search, dict):
            continue
        for hit in search.get("hits", []) or []:
            if not isinstance(hit, dict):
                continue
            text = " ".join(str(hit.get(key, "")) for key in ("title", "snippet", "url"))
            for key in config_keys_from_text(text):
                result.append(
                    finding(
                        source_name="openclaw_docs_search",
                        claim_type="config_key",
                        claim=f"OpenClaw docs search mentions config key `{key}`.",
                        confidence=0.55,
                        recommended_next_probe_names=["configs"],
                    )
                )
    return result


def findings_from_docs_pages(obs: Dict[str, Any]) -> List[Finding]:
    result: List[Finding] = []
    for page in obs.get("pages", []) or []:
        if not isinstance(page, dict):
            continue
        text = "\n".join(
            [
                str(page.get("title", "")),
                str(page.get("content_excerpt", "")),
                "\n".join(str(ex.get("excerpt", "")) for ex in page.get("relevant_excerpts", []) if isinstance(ex, dict)),
            ]
        )
        source = str(page.get("source") or page.get("requested_url") or "")
        for key in config_keys_from_text(text):
            next_probe = "openclaw_media_image_config" if key.startswith("tools.media.image") else "configs"
            result.append(
                finding(
                    source_name="openclaw_docs_pages",
                    claim_type="config_key",
                    claim=f"OpenClaw docs page {source} documents or references config key `{key}`.",
                    confidence=0.7,
                    recommended_next_probe_names=[next_probe],
                )
            )
        if text_contains_any(text, ["workaround", "temporary fix", "set ", "configure "]):
            result.append(
                finding(
                    source_name="openclaw_docs_pages",
                    claim_type="workaround",
                    claim=f"OpenClaw docs page {source} appears to describe a workaround or configuration path relevant to the current signature.",
                    confidence=0.5,
                    recommended_next_probe_names=["configs", "local_search"],
                )
            )
    return result


def findings_from_changelog(obs: Dict[str, Any]) -> List[Finding]:
    result: List[Finding] = []
    source = str(obs.get("source") or "")
    for hit in obs.get("relevant_lines", []) or []:
        if not isinstance(hit, dict):
            continue
        context = str(hit.get("context") or "")
        matched = ", ".join(str(term) for term in hit.get("matched_terms", [])[:4])
        low = context.lower()
        if text_contains_any(low, ["fix", "fixed", "support", "add ", "adds ", "timeout", "config"]):
            result.append(
                finding(
                    source_name="openclaw_changelog_slice",
                    claim_type="version_signal",
                    claim=f"OpenClaw changelog has a potentially relevant entry for {matched or 'the current signature'}: {context[:500]}",
                    confidence=0.6,
                    recommended_next_probe_names=["versions"],
                )
            )
        for key in config_keys_from_text(context):
            result.append(
                finding(
                    source_name="openclaw_changelog_slice",
                    claim_type="config_key",
                    claim=f"OpenClaw changelog {source} references config key `{key}`.",
                    confidence=0.55,
                    recommended_next_probe_names=["configs"],
                )
            )
    return result


def findings_from_registry(obs: Dict[str, Any]) -> List[Finding]:
    installed = [str(v) for v in obs.get("installed_versions", []) if v]
    dist_tags = obs.get("dist_tags", {}) if isinstance(obs.get("dist_tags"), dict) else {}
    latest = dist_tags.get("latest")
    if latest and installed and str(latest) not in installed:
        return [
            finding(
                source_name="openclaw_registry_versions",
                claim_type="version_signal",
                claim=f"npm registry shows latest OpenClaw `{latest}` while installed version is {', '.join(installed)}.",
                confidence=0.5,
                risk_level="medium",
                recommended_next_probe_names=["versions"],
            )
        ]
    return []


def findings_from_issues(obs: Dict[str, Any]) -> List[Finding]:
    result: List[Finding] = []
    for search in obs.get("searches", []) or []:
        if not isinstance(search, dict):
            continue
        for item in search.get("items", []) or []:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "")
            body = str(item.get("body_excerpt") or "")
            url = str(item.get("html_url") or "")
            state = str(item.get("state") or "")
            claim_type = "known_issue" if state != "closed" else "fixed_upstream"
            result.append(
                finding(
                    source_name="openclaw_github_issues",
                    claim_type=claim_type,
                    claim=f"GitHub issue {url or item.get('number')} may match: {title}",
                    confidence=0.55,
                    recommended_next_probe_names=["local_search"],
                )
            )
            if text_contains_any(body, ["workaround", "current workaround", "temporary workaround"]):
                result.append(
                    finding(
                        source_name="openclaw_github_issues",
                        claim_type="workaround",
                        claim=f"GitHub issue {url or item.get('number')} mentions a workaround for: {title}",
                        confidence=0.55,
                        recommended_next_probe_names=["configs", "local_search"],
                    )
                )
    return result


def findings_from_issue_comments(obs: Dict[str, Any]) -> List[Finding]:
    result: List[Finding] = []
    for issue in obs.get("comments_by_issue", []) or []:
        if not isinstance(issue, dict):
            continue
        number = issue.get("issue_number")
        for comment in issue.get("comments", []) or []:
            if not isinstance(comment, dict):
                continue
            body = str(comment.get("body_excerpt") or "")
            url = str(comment.get("html_url") or "")
            if text_contains_any(body, ["workaround", "temporary", "set ", "configure "]):
                result.append(
                    finding(
                        source_name="openclaw_github_issue_comments",
                        claim_type="workaround",
                        claim=f"Comment on GitHub issue {number} may contain a workaround: {url}",
                        confidence=0.5,
                        recommended_next_probe_names=["configs", "local_search"],
                    )
                )
            if text_contains_any(body, ["fixed", "merged", "released", "available in"]):
                result.append(
                    finding(
                        source_name="openclaw_github_issue_comments",
                        claim_type="fixed_upstream",
                        claim=f"Comment on GitHub issue {number} may indicate an upstream fix: {url}",
                        confidence=0.5,
                        risk_level="medium",
                        recommended_next_probe_names=["versions"],
                    )
                )
    return result


def findings_from_prs(obs: Dict[str, Any]) -> List[Finding]:
    result: List[Finding] = []
    for search in obs.get("searches", []) or []:
        if not isinstance(search, dict):
            continue
        for item in search.get("items", []) or []:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "")
            pr = item.get("pull_request") if isinstance(item.get("pull_request"), dict) else {}
            merged_at = pr.get("merged_at")
            claim_type = "fixed_upstream" if merged_at else "known_issue"
            result.append(
                finding(
                    source_name="openclaw_github_prs",
                    claim_type=claim_type,
                    claim=f"GitHub PR {item.get('html_url') or item.get('number')} may be relevant: {title}",
                    confidence=0.5,
                    risk_level="medium" if claim_type == "fixed_upstream" else "low",
                    recommended_next_probe_names=["versions"] if claim_type == "fixed_upstream" else ["local_search"],
                )
            )
    return result


def findings_from_pr_details(obs: Dict[str, Any]) -> List[Finding]:
    result: List[Finding] = []
    for pr in obs.get("prs", []) or []:
        if not isinstance(pr, dict):
            continue
        details = pr.get("details") if isinstance(pr.get("details"), dict) else {}
        title = str(details.get("title") or "")
        url = str(details.get("html_url") or pr.get("details_source") or "")
        merged = bool(details.get("merged") or details.get("merged_at"))
        if details:
            result.append(
                finding(
                    source_name="openclaw_github_pr_details",
                    claim_type="fixed_upstream" if merged else "known_issue",
                    claim=f"GitHub PR details {url} {'show a merged fix' if merged else 'describe an unmerged relevant change'}: {title}",
                    confidence=0.65 if merged else 0.5,
                    risk_level="medium" if merged else "low",
                    recommended_next_probe_names=["versions"] if merged else ["local_search"],
                )
            )
        for file in pr.get("files", []) or []:
            if not isinstance(file, dict):
                continue
            text = "\n".join([str(file.get("filename") or ""), str(file.get("patch_excerpt") or "")])
            for key in config_keys_from_text(text):
                result.append(
                    finding(
                        source_name="openclaw_github_pr_details",
                        claim_type="config_key",
                        claim=f"GitHub PR {url} references config key `{key}` in {file.get('filename')}.",
                        confidence=0.6,
                        recommended_next_probe_names=["configs"],
                    )
                )
    return result


def findings_from_rag_context(obs: Dict[str, Any]) -> List[Finding]:
    search = obs.get("search", {}) if isinstance(obs.get("search"), dict) else {}
    results = search.get("results", [])
    if not isinstance(results, list):
        return []

    findings: List[Finding] = []
    for result in results[:5]:
        if not isinstance(result, dict):
            continue
        excerpt = str(result.get("text_excerpt") or "")
        title = str(result.get("title") or result.get("source_path") or result.get("chunk_id") or "")
        for key in config_keys_from_text(excerpt):
            next_probe = "openclaw_media_image_config" if key.startswith("tools.media.image") else "configs"
            findings.append(
                finding(
                    source_type="rag",
                    source_name="rag_context",
                    claim_type="config_key",
                    claim=f"Historical RAG result {title} references config key `{key}`.",
                    confidence=0.45,
                    recommended_next_probe_names=[next_probe],
                )
            )
        if text_contains_any(excerpt, ["workaround", "temporary fix", "set ", "configure "]):
            findings.append(
                finding(
                    source_type="rag",
                    source_name="rag_context",
                    claim_type="workaround",
                    claim=f"Historical RAG result {title} may describe a workaround relevant to the current signature.",
                    confidence=0.4,
                    recommended_next_probe_names=["configs", "local_search"],
                )
            )
    return findings


def findings_from_upstream_observation(obs: Dict[str, Any]) -> List[Finding]:
    name = obs.get("name")
    if name == "rag_context":
        return findings_from_rag_context(obs)
    if name == "openclaw_docs_search":
        return findings_from_docs_search(obs)
    if name == "openclaw_docs_pages":
        return findings_from_docs_pages(obs)
    if name == "openclaw_changelog_slice":
        return findings_from_changelog(obs)
    if name == "openclaw_registry_versions":
        return findings_from_registry(obs)
    if name == "openclaw_github_issues":
        return findings_from_issues(obs)
    if name == "openclaw_github_issue_comments":
        return findings_from_issue_comments(obs)
    if name == "openclaw_github_prs":
        return findings_from_prs(obs)
    if name == "openclaw_github_pr_details":
        return findings_from_pr_details(obs)
    return []


def add_upstream_findings_for_observation(state: OCFixState, obs: Dict[str, Any]) -> OCFixState:
    working_state = state
    for item in findings_from_upstream_observation(obs):
        working_state = add_finding(working_state, item)
    return working_state
