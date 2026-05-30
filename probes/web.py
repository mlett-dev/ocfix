from __future__ import annotations

import html
import json
import re
import urllib.parse
from typing import Any, Dict, List, Optional

from common import cap, is_web_enabled, run_cmd
from config import (
    OPENCLAW_GITHUB_REPO,
    OPENCLAW_NPM_PACKAGE,
    WEB_CACHE_TTL_SECONDS,
    WEB_DOCS_CACHE_TTL_SECONDS,
    WEB_ISSUES_CACHE_TTL_SECONDS,
    WEB_MAX_CHANGELOG_CHARS,
    WEB_MAX_CHANGELOG_RELEVANT_LINES,
    WEB_MAX_COMMENT_ISSUES,
    WEB_MAX_COMMENTS_PER_ISSUE,
    WEB_MAX_DOCS_PAGE_CHARS,
    WEB_MAX_DOCS_PAGES,
    WEB_MAX_DOCS_QUERIES,
    WEB_MAX_ISSUE_QUERIES,
    WEB_MAX_ISSUES,
    WEB_MAX_PATCH_CHARS,
    WEB_MAX_PR_DETAILS,
    WEB_MAX_PR_FILES,
    WEB_MAX_PR_QUERIES,
    WEB_MAX_PRS,
    WEB_MAX_RELEASES,
    WEB_TIMEOUT_SECONDS,
    WEB_UPSTREAM_EVAL_MAX_CHARS,
)
from llm import llm_json
from ocfix_types import OCFixState
from reports import compact_cmd_result, compact_observation
from state import build_search_terms, current_evidence_text, infer_npm_package
from web_cache import html_to_text, web_get_json, web_get_text


def parse_openclaw_version_from_text(text: str) -> Optional[str]:
    # Beispiele:
    # OpenClaw 2026.5.2 (8b2a6e5)
    # 2026.5.3-1
    m = re.search(r"OpenClaw\s+([0-9]{4}\.[0-9]{1,2}\.[0-9]{1,2}(?:[-.][A-Za-z0-9]+)*)", text)
    if m:
        return m.group(1)

    m = re.search(r"\b([0-9]{4}\.[0-9]{1,2}\.[0-9]{1,2}(?:[-.][A-Za-z0-9]+)*)\b", text)
    if m:
        return m.group(1)

    return None


def installed_openclaw_versions_from_observations(state: OCFixState) -> List[str]:
    versions: List[str] = []

    for obs in state.get("observations", []) or []:
        if not isinstance(obs, dict) or obs.get("name") != "versions":
            continue

        for r in obs.get("results", []) or []:
            if not isinstance(r, dict):
                continue

            cmd = " ".join(str(x) for x in r.get("cmd", []))
            if "openclaw" not in cmd or "--version" not in cmd:
                continue

            combined = f"{r.get('stdout', '')}\n{r.get('stderr', '')}"
            v = parse_openclaw_version_from_text(combined)
            if v and v not in versions:
                versions.append(v)

    if versions:
        return versions

    r = run_cmd(["openclaw", "--version"], timeout=8)
    v = parse_openclaw_version_from_text(f"{r.get('stdout', '')}\n{r.get('stderr', '')}")
    return [v] if v else []


def simplify_github_release(item: Dict[str, Any]) -> Dict[str, Any]:
    body = item.get("body") or ""

    return {
        "tag_name": item.get("tag_name"),
        "name": item.get("name"),
        "draft": item.get("draft"),
        "prerelease": item.get("prerelease"),
        "published_at": item.get("published_at"),
        "html_url": item.get("html_url"),
        "body_excerpt": cap(body, 3500),
    }


def simplify_github_issue(item: Dict[str, Any]) -> Dict[str, Any]:
    body = item.get("body") or ""

    return {
        "number": item.get("number"),
        "title": item.get("title"),
        "state": item.get("state"),
        "html_url": item.get("html_url"),
        "created_at": item.get("created_at"),
        "updated_at": item.get("updated_at"),
        "closed_at": item.get("closed_at"),
        "comments": item.get("comments"),
        "labels": [
            label.get("name") for label in item.get("labels", []) if isinstance(label, dict) and label.get("name")
        ][:12],
        "body_excerpt": cap(body, 2500),
    }


def simplify_github_comment(item: Dict[str, Any]) -> Dict[str, Any]:
    body = item.get("body") or ""

    user = item.get("user") if isinstance(item.get("user"), dict) else {}

    return {
        "id": item.get("id"),
        "user": user.get("login"),
        "created_at": item.get("created_at"),
        "updated_at": item.get("updated_at"),
        "html_url": item.get("html_url"),
        "body_excerpt": cap(body, 2500),
    }


def simplify_github_pr_item(item: Dict[str, Any]) -> Dict[str, Any]:
    body = item.get("body") or ""
    pr = item.get("pull_request") if isinstance(item.get("pull_request"), dict) else {}

    return {
        "number": item.get("number"),
        "title": item.get("title"),
        "state": item.get("state"),
        "html_url": item.get("html_url"),
        "created_at": item.get("created_at"),
        "updated_at": item.get("updated_at"),
        "closed_at": item.get("closed_at"),
        "comments": item.get("comments"),
        "labels": [
            label.get("name") for label in item.get("labels", []) if isinstance(label, dict) and label.get("name")
        ][:12],
        "pull_request": {
            "url": pr.get("url"),
            "html_url": pr.get("html_url"),
            "merged_at": pr.get("merged_at"),
        },
        "body_excerpt": cap(body, 2500),
    }


def strip_ansi(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text or "")


def clean_docs_snippet(text: str) -> str:
    text = strip_ansi(text)
    text = re.sub(r"</?(?:mark|b)>", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def parse_openclaw_docs_output(output: str) -> List[Dict[str, Any]]:
    """
    Parse von `openclaw docs "query"`.
    Wichtig: openclaw docs liefert nur eine Trefferliste/Snippets, nicht den vollen Seiteninhalt.
    """
    lines = strip_ansi(output).splitlines()
    hits: List[Dict[str, Any]] = []

    current: Optional[Dict[str, Any]] = None
    for line in lines:
        raw = line.rstrip()
        m = re.match(r"^\s*-\s+(.+?)\s+\((docs\.openclaw\.ai/[^)]+)\)\s*$", raw)
        if m:
            if current:
                hits.append(current)
            current = {
                "title": clean_docs_snippet(m.group(1)),
                "url": "https://" + m.group(2),
                "snippet": "",
            }
            continue

        if current and raw.strip() and not raw.strip().startswith("Docs search:"):
            snippet = clean_docs_snippet(raw)
            if snippet:
                current["snippet"] = (current.get("snippet", "") + " " + snippet).strip()

    if current:
        hits.append(current)

    return hits[:12]


def relevant_terms_for_text(state: OCFixState, limit: int = 12) -> List[str]:
    terms: List[str] = []

    pkg = infer_npm_package(state)
    if pkg:
        terms.append(pkg)

    for term in build_search_terms(state):
        if term.startswith("/home/") or term.startswith("~"):
            continue
        if 3 <= len(term) <= 120:
            terms.append(term)

    sig = state.get("signature", {}) or {}
    affected = sig.get("affected_component")
    if affected and affected != "unknown":
        terms.append(str(affected))

    cleaned: List[str] = []
    for term in terms:
        term = clean_docs_snippet(str(term))
        if term and term.lower() not in [x.lower() for x in cleaned]:
            cleaned.append(term)
    return cleaned[:limit]


def excerpts_for_terms(
    text: str, terms: List[str], *, max_excerpts: int = 8, context: int = 450
) -> List[Dict[str, str]]:
    plain = text or ""
    low = plain.lower()
    excerpts: List[Dict[str, str]] = []
    seen_spans: List[tuple[int, int]] = []

    for term in terms:
        t = (term or "").strip()
        if len(t) < 3:
            continue
        idx = low.find(t.lower())
        if idx < 0 and " " in t:
            # Fallback: verwende das auffälligste Token.
            tokens = [x for x in re.split(r"\W+", t) if len(x) >= 5]
            for token in tokens:
                idx = low.find(token.lower())
                if idx >= 0:
                    t = token
                    break
        if idx < 0:
            continue

        start = max(0, idx - context)
        end = min(len(plain), idx + len(t) + context)
        if any(not (end < s or start > e) for s, e in seen_spans):
            continue
        seen_spans.append((start, end))
        excerpt = plain[start:end].strip()
        excerpt = re.sub(r"\s+", " ", excerpt)
        excerpts.append({"term": t, "excerpt": cap(excerpt, 1200)})
        if len(excerpts) >= max_excerpts:
            break

    return excerpts


def docs_urls_from_observations(state: OCFixState) -> List[str]:
    urls: List[str] = []
    for obs in state.get("observations", []) or []:
        if not isinstance(obs, dict) or obs.get("name") != "openclaw_docs_search":
            continue
        for search in obs.get("searches", []) or []:
            if not isinstance(search, dict):
                continue
            for hit in search.get("hits", []) or []:
                if not isinstance(hit, dict):
                    continue
                url = str(hit.get("url") or "")
                if url.startswith("https://docs.openclaw.ai/") and url not in urls:
                    urls.append(url)
    return urls[:WEB_MAX_DOCS_PAGES]


def strip_fragment(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    return urllib.parse.urlunparse(parsed._replace(fragment=""))


def version_variants(version: str) -> List[str]:
    version = (version or "").strip()
    if not version:
        return []
    variants = [version]
    if version.startswith("v"):
        variants.append(version[1:])
    else:
        variants.append("v" + version)
    return list(dict.fromkeys(variants))


def changelog_version_headings(text: str, limit: int = 40) -> List[str]:
    headings: List[str] = []
    for line in text.splitlines():
        if re.search(r"\b[vV]?20\d{2}\.\d{1,2}\.\d{1,2}(?:[-.][A-Za-z0-9]+)*\b", line):
            stripped = line.strip()
            if stripped and stripped not in headings:
                headings.append(stripped[:250])
        if len(headings) >= limit:
            break
    return headings


def slice_changelog_since_installed(changelog: str, installed_versions: List[str]) -> Dict[str, Any]:
    if not changelog:
        return {"mode": "empty", "slice_excerpt": ""}

    best_pos: Optional[int] = None
    matched: Optional[str] = None

    for version in installed_versions:
        for variant in version_variants(version):
            m = re.search(rf"(?im)^.*\b{re.escape(variant)}\b.*$", changelog)
            if m and (best_pos is None or m.start() < best_pos):
                best_pos = m.start()
                matched = variant

    if best_pos is None:
        return {
            "mode": "installed_version_not_found_top_excerpt",
            "matched_installed_version": None,
            "slice_excerpt": cap(changelog[:WEB_MAX_CHANGELOG_CHARS], WEB_MAX_CHANGELOG_CHARS),
        }

    newer = changelog[:best_pos]
    return {
        "mode": "newer_than_installed_version",
        "matched_installed_version": matched,
        "slice_excerpt": cap(newer, WEB_MAX_CHANGELOG_CHARS),
    }


def changelog_relevant_lines(changelog: str, terms: List[str]) -> List[Dict[str, Any]]:
    if not changelog or not terms:
        return []

    lines = changelog.splitlines()
    hits: List[Dict[str, Any]] = []
    for idx, line in enumerate(lines):
        low = line.lower()
        matched = [term for term in terms if term and term.lower() in low]
        if not matched:
            continue
        start = max(0, idx - 2)
        end = min(len(lines), idx + 3)
        context = "\n".join(f"{i + 1}: {lines[i]}" for i in range(start, end))
        hits.append(
            {
                "line": idx + 1,
                "matched_terms": matched[:5],
                "context": cap(context, 1600),
            }
        )
        if len(hits) >= WEB_MAX_CHANGELOG_RELEVANT_LINES:
            break
    return hits


def pr_numbers_from_pr_search_observation(obs: Dict[str, Any]) -> List[int]:
    numbers: List[int] = []
    if obs.get("name") != "openclaw_github_prs":
        return numbers
    for search in obs.get("searches", []) or []:
        if not isinstance(search, dict):
            continue
        for item in search.get("items", []) or []:
            if not isinstance(item, dict):
                continue
            number = item.get("number")
            if isinstance(number, int) and number not in numbers:
                numbers.append(number)
    return numbers


def pr_numbers_from_observations(state: OCFixState) -> List[int]:
    numbers: List[int] = []
    for obs in state.get("observations", []) or []:
        if not isinstance(obs, dict):
            continue
        for number in pr_numbers_from_pr_search_observation(obs):
            if number not in numbers:
                numbers.append(number)
    return numbers[:WEB_MAX_PR_DETAILS]


def simplify_github_pr_details(item: Dict[str, Any]) -> Dict[str, Any]:
    body = item.get("body") or ""
    user = item.get("user") if isinstance(item.get("user"), dict) else {}
    base = item.get("base") if isinstance(item.get("base"), dict) else {}
    head = item.get("head") if isinstance(item.get("head"), dict) else {}
    return {
        "number": item.get("number"),
        "title": item.get("title"),
        "state": item.get("state"),
        "draft": item.get("draft"),
        "merged": item.get("merged"),
        "merged_at": item.get("merged_at"),
        "merge_commit_sha": item.get("merge_commit_sha"),
        "html_url": item.get("html_url"),
        "user": user.get("login"),
        "created_at": item.get("created_at"),
        "updated_at": item.get("updated_at"),
        "closed_at": item.get("closed_at"),
        "changed_files": item.get("changed_files"),
        "additions": item.get("additions"),
        "deletions": item.get("deletions"),
        "base": {"ref": base.get("ref"), "sha": base.get("sha")},
        "head": {"ref": head.get("ref"), "sha": head.get("sha")},
        "body_excerpt": cap(body, 3500),
    }


def simplify_github_pr_file(item: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "filename": item.get("filename"),
        "status": item.get("status"),
        "additions": item.get("additions"),
        "deletions": item.get("deletions"),
        "changes": item.get("changes"),
        "blob_url": item.get("blob_url"),
        "raw_url": item.get("raw_url"),
        "patch_excerpt": cap(item.get("patch", ""), WEB_MAX_PATCH_CHARS),
    }


def github_search_quote(term: str) -> str:
    term = re.sub(r"\s+", " ", (term or "").strip())
    term = term.replace('"', "").replace("'", "")

    if not term:
        return ""

    # GitHub Search funktioniert für exakte Fehlermeldungen besser mit Quotes.
    if " " in term or any(ch in term for ch in ":/\\"):
        return f'"{term}"'

    return term


def build_github_issue_search_terms(state: OCFixState) -> List[str]:
    text = current_evidence_text(state, 40000)
    terms: List[str] = []

    pkg = infer_npm_package(state)
    if pkg:
        terms.append(pkg)

    # Exakte Fehlerphrasen zuerst, aber nicht zu lang.
    exact_patterns = [
        r"Cannot find package ['\"]([^'\"]+)['\"]",
        r"Cannot find module ['\"]([^'\"]+)['\"]",
        r"ERR_MODULE_NOT_FOUND",
        r"Playwright is not available",
        r"Headers Timeout Error",
        r"LLM idle timeout",
    ]

    for pat in exact_patterns:
        m = re.search(pat, text, re.I)
        if not m:
            continue

        phrase = m.group(0)
        if pkg and pkg not in phrase:
            phrase = f"{phrase} {pkg}"
        terms.append(phrase)

    # Search terms aus Signatur/User-Problem wiederverwenden, aber lange Pfade vermeiden.
    for term in build_search_terms(state):
        if len(term) > 90:
            continue
        if term.startswith("/home/") or term.startswith("~"):
            continue
        terms.append(term)

    # Betroffene OpenClaw-Komponente kann Issues besser treffen.
    sig = state.get("signature", {}) or {}
    affected = sig.get("affected_component") if isinstance(sig, dict) else None
    if affected and affected != "unknown":
        terms.append(f"openclaw {affected}")

    cleaned: List[str] = []
    for term in terms:
        term = re.sub(r"\s+", " ", str(term).strip())
        if 4 <= len(term) <= 120 and term not in cleaned:
            cleaned.append(term)

    return cleaned[:WEB_MAX_ISSUE_QUERIES]


def build_github_issue_queries(state: OCFixState) -> List[str]:
    repo = OPENCLAW_GITHUB_REPO
    queries: List[str] = []

    for term in build_github_issue_search_terms(state):
        quoted = github_search_quote(term)
        if not quoted:
            continue
        queries.append(f"repo:{repo} is:issue {quoted}")

    return queries[:WEB_MAX_ISSUE_QUERIES]


def build_github_pr_queries(state: OCFixState) -> List[str]:
    repo = OPENCLAW_GITHUB_REPO
    queries: List[str] = []

    for term in build_github_issue_search_terms(state)[:WEB_MAX_PR_QUERIES]:
        quoted = github_search_quote(term)
        if not quoted:
            continue
        queries.append(f"repo:{repo} is:pr {quoted}")

    return queries[:WEB_MAX_PR_QUERIES]


def build_docs_search_queries(state: OCFixState) -> List[str]:
    text = current_evidence_text(state, 40000)
    queries: List[str] = []

    pkg = infer_npm_package(state)
    sig = state.get("signature", {}) or {}
    affected = sig.get("affected_component") if isinstance(sig, dict) else None

    if affected and affected != "unknown":
        queries.append(str(affected))
        queries.append(f"{affected} plugin")

    if pkg:
        queries.append(pkg)

    # Gute Doku-Suchbegriffe sind meist kürzer und konzeptueller als GitHub-Issue-Queries.
    docs_specific = [
        "matrix plugin" if "matrix" in text.lower() else "",
        "browser playwright" if "playwright" in text.lower() or "browser" in text.lower() else "",
        "gateway config" if "gateway" in text.lower() else "",
        "doctor" if "doctor" in text.lower() else "",
        "plugin migration" if "plugin" in text.lower() else "",
        "npm install" if "npm" in text.lower() else "",
    ]
    queries.extend([q for q in docs_specific if q])

    for term in build_search_terms(state):
        term = str(term).strip()
        if len(term) > 60:
            continue
        if term.startswith("/home/") or term.startswith("~"):
            continue
        if any(x in term.lower() for x in ["cannot find package", "err_module_not_found"]):
            # Für docs.openclaw.ai sind rohe Stacktrace-Fehler meist zu spezifisch.
            continue
        queries.append(term)

    cleaned: List[str] = []
    for q in queries:
        q = re.sub(r"\s+", " ", str(q).strip())
        if 3 <= len(q) <= 80 and q not in cleaned:
            cleaned.append(q)

    return cleaned[:WEB_MAX_DOCS_QUERIES]


def simplify_npm_version_meta(version: str, meta: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "version": version,
        "name": meta.get("name"),
        "dependencies": meta.get("dependencies", {}),
        "optionalDependencies": meta.get("optionalDependencies", {}),
        "peerDependencies": meta.get("peerDependencies", {}),
        "bin": meta.get("bin"),
        "engines": meta.get("engines", {}),
        "dist": {
            "tarball": (meta.get("dist") or {}).get("tarball"),
            "shasum": (meta.get("dist") or {}).get("shasum"),
            "integrity": (meta.get("dist") or {}).get("integrity"),
        },
    }


def npm_versions_to_include(data: Dict[str, Any], installed_versions: List[str]) -> List[str]:
    versions = data.get("versions", {}) if isinstance(data, dict) else {}
    dist_tags = data.get("dist-tags", {}) if isinstance(data, dict) else {}

    result: List[str] = []

    for v in installed_versions:
        if v in versions and v not in result:
            result.append(v)

    for tag in ("latest", "beta", "next"):
        v = dist_tags.get(tag)
        if v and v in versions and v not in result:
            result.append(v)

    return result[:8]


def probe_openclaw_github_releases(state: OCFixState) -> Dict[str, Any]:
    if not is_web_enabled(state):
        return {
            "name": "openclaw_github_releases",
            "enabled": False,
            "skipped": "web disabled; use --web or OCFIX_ENABLE_WEB=1",
        }

    repo = OPENCLAW_GITHUB_REPO
    url = f"https://api.github.com/repos/{repo}/releases?per_page={WEB_MAX_RELEASES}"
    result = web_get_json(url, ttl_seconds=WEB_CACHE_TTL_SECONDS)

    releases: List[Dict[str, Any]] = []
    if result.get("ok") and isinstance(result.get("data"), list):
        releases = [
            simplify_github_release(item) for item in result["data"][:WEB_MAX_RELEASES] if isinstance(item, dict)
        ]

    return {
        "name": "openclaw_github_releases",
        "enabled": True,
        "repo": repo,
        "source": url,
        "ok": result.get("ok"),
        "status": result.get("status"),
        "cache_hit": result.get("cache_hit"),
        "fetched_at": result.get("fetched_at"),
        "error": result.get("error"),
        "releases": releases,
    }


def probe_openclaw_github_issues(state: OCFixState) -> Dict[str, Any]:
    if not is_web_enabled(state):
        return {
            "name": "openclaw_github_issues",
            "enabled": False,
            "skipped": "web disabled; use --web or OCFIX_ENABLE_WEB=1",
        }

    repo = OPENCLAW_GITHUB_REPO
    queries = build_github_issue_queries(state)

    if not queries:
        return {
            "name": "openclaw_github_issues",
            "enabled": True,
            "repo": repo,
            "ok": True,
            "queries": [],
            "searches": [],
            "note": "no useful issue search terms inferred",
        }

    searches: List[Dict[str, Any]] = []
    seen_issue_urls: set[str] = set()

    for query in queries:
        params = urllib.parse.urlencode(
            {
                "q": query,
                "per_page": str(WEB_MAX_ISSUES),
            }
        )
        url = f"https://api.github.com/search/issues?{params}"
        result = web_get_json(url, ttl_seconds=WEB_ISSUES_CACHE_TTL_SECONDS)

        items: List[Dict[str, Any]] = []
        total_count = None
        incomplete_results = None

        if result.get("ok") and isinstance(result.get("data"), dict):
            data = result["data"]
            total_count = data.get("total_count")
            incomplete_results = data.get("incomplete_results")

            for item in data.get("items", [])[:WEB_MAX_ISSUES]:
                if not isinstance(item, dict):
                    continue

                html_url = item.get("html_url")
                if html_url in seen_issue_urls:
                    continue
                if html_url:
                    seen_issue_urls.add(html_url)

                items.append(simplify_github_issue(item))

        searches.append(
            {
                "query": query,
                "source": url,
                "ok": result.get("ok"),
                "status": result.get("status"),
                "cache_hit": result.get("cache_hit"),
                "fetched_at": result.get("fetched_at"),
                "error": result.get("error"),
                "total_count": total_count,
                "incomplete_results": incomplete_results,
                "items": items,
            }
        )

    return {
        "name": "openclaw_github_issues",
        "enabled": True,
        "repo": repo,
        "queries": queries,
        "searches": searches,
    }


def issue_numbers_from_issue_search_observation(obs: Dict[str, Any]) -> List[int]:
    numbers: List[int] = []

    if obs.get("name") != "openclaw_github_issues":
        return numbers

    for search in obs.get("searches", []) or []:
        if not isinstance(search, dict):
            continue
        for item in search.get("items", []) or []:
            if not isinstance(item, dict):
                continue
            number = item.get("number")
            if isinstance(number, int) and number not in numbers:
                numbers.append(number)

    return numbers


def issue_numbers_from_observations(state: OCFixState) -> List[int]:
    numbers: List[int] = []

    for obs in state.get("observations", []) or []:
        if not isinstance(obs, dict):
            continue
        for number in issue_numbers_from_issue_search_observation(obs):
            if number not in numbers:
                numbers.append(number)

    return numbers[:WEB_MAX_COMMENT_ISSUES]


def probe_openclaw_github_issue_comments(state: OCFixState) -> Dict[str, Any]:
    if not is_web_enabled(state):
        return {
            "name": "openclaw_github_issue_comments",
            "enabled": False,
            "skipped": "web disabled; use --web or OCFIX_ENABLE_WEB=1",
        }

    repo = OPENCLAW_GITHUB_REPO
    numbers = issue_numbers_from_observations(state)

    if not numbers:
        return {
            "name": "openclaw_github_issue_comments",
            "enabled": True,
            "repo": repo,
            "ok": True,
            "issue_numbers": [],
            "comments_by_issue": [],
            "note": "No issue numbers available from openclaw_github_issues; comments not fetched.",
        }

    comments_by_issue: List[Dict[str, Any]] = []
    for number in numbers:
        url = f"https://api.github.com/repos/{repo}/issues/{number}/comments?per_page={WEB_MAX_COMMENTS_PER_ISSUE}"
        result = web_get_json(url, ttl_seconds=WEB_ISSUES_CACHE_TTL_SECONDS)
        comments: List[Dict[str, Any]] = []
        if result.get("ok") and isinstance(result.get("data"), list):
            comments = [
                simplify_github_comment(item)
                for item in result.get("data", [])[:WEB_MAX_COMMENTS_PER_ISSUE]
                if isinstance(item, dict)
            ]
        comments_by_issue.append(
            {
                "issue_number": number,
                "source": url,
                "ok": result.get("ok"),
                "status": result.get("status"),
                "cache_hit": result.get("cache_hit"),
                "fetched_at": result.get("fetched_at"),
                "error": result.get("error"),
                "comments": comments,
            }
        )

    return {
        "name": "openclaw_github_issue_comments",
        "enabled": True,
        "repo": repo,
        "issue_numbers": numbers,
        "comments_by_issue": comments_by_issue,
    }


def probe_openclaw_github_prs(state: OCFixState) -> Dict[str, Any]:
    if not is_web_enabled(state):
        return {
            "name": "openclaw_github_prs",
            "enabled": False,
            "skipped": "web disabled; use --web or OCFIX_ENABLE_WEB=1",
        }

    repo = OPENCLAW_GITHUB_REPO
    queries = build_github_pr_queries(state)

    if not queries:
        return {
            "name": "openclaw_github_prs",
            "enabled": True,
            "repo": repo,
            "ok": True,
            "queries": [],
            "searches": [],
            "note": "No PR search queries derived from current state.",
        }

    searches: List[Dict[str, Any]] = []
    seen_numbers: set[int] = set()

    for query in queries:
        params = urllib.parse.urlencode(
            {
                "q": query,
                "sort": "updated",
                "order": "desc",
                "per_page": str(WEB_MAX_PRS),
            }
        )
        url = f"https://api.github.com/search/issues?{params}"
        result = web_get_json(url, ttl_seconds=WEB_ISSUES_CACHE_TTL_SECONDS)

        items: List[Dict[str, Any]] = []
        data = result.get("data") if isinstance(result.get("data"), dict) else {}
        if result.get("ok") and isinstance(data, dict):
            for item in data.get("items", [])[:WEB_MAX_PRS]:
                if not isinstance(item, dict):
                    continue
                number = item.get("number")
                if isinstance(number, int) and number in seen_numbers:
                    continue
                if isinstance(number, int):
                    seen_numbers.add(number)
                items.append(simplify_github_pr_item(item))

        searches.append(
            {
                "query": query,
                "source": url,
                "ok": result.get("ok"),
                "status": result.get("status"),
                "cache_hit": result.get("cache_hit"),
                "fetched_at": result.get("fetched_at"),
                "error": result.get("error"),
                "total_count": data.get("total_count") if isinstance(data, dict) else None,
                "incomplete_results": data.get("incomplete_results") if isinstance(data, dict) else None,
                "items": items,
            }
        )

    return {
        "name": "openclaw_github_prs",
        "enabled": True,
        "repo": repo,
        "queries": queries,
        "searches": searches,
    }


def probe_openclaw_docs_search(state: OCFixState) -> Dict[str, Any]:
    if not is_web_enabled(state):
        return {
            "name": "openclaw_docs_search",
            "enabled": False,
            "skipped": "web disabled; use --web or OCFIX_ENABLE_WEB=1",
        }

    queries = build_docs_search_queries(state)
    searches: List[Dict[str, Any]] = []

    if not queries:
        return {
            "name": "openclaw_docs_search",
            "enabled": True,
            "queries": [],
            "searches": [],
            "note": "No docs search queries derived from current state.",
        }

    for query in queries:
        # openclaw docs liefert nur Trefferliste/Snippets; das ist trotzdem als Navigationshinweis wertvoll.
        result = run_cmd(["openclaw", "docs", query], timeout=WEB_TIMEOUT_SECONDS)
        combined = f"{result.get('stdout', '')}\n{result.get('stderr', '')}"
        searches.append(
            {
                "query": query,
                "cmd_result": compact_cmd_result(result, 3000),
                "hits": parse_openclaw_docs_output(combined),
                "note": "openclaw docs returns a result list/snippets, not full page content.",
            }
        )

    return {
        "name": "openclaw_docs_search",
        "enabled": True,
        "queries": queries,
        "searches": searches,
        "note": "Docs results are navigation hints only; use page URLs for manual follow-up if needed.",
    }


def probe_openclaw_docs_pages(state: OCFixState) -> Dict[str, Any]:
    if not is_web_enabled(state):
        return {
            "name": "openclaw_docs_pages",
            "enabled": False,
            "skipped": "web disabled; use --web or OCFIX_ENABLE_WEB=1",
        }

    urls = docs_urls_from_observations(state)
    terms = relevant_terms_for_text(state)

    if not urls:
        return {
            "name": "openclaw_docs_pages",
            "enabled": True,
            "urls": [],
            "pages": [],
            "note": "No docs URLs available from openclaw_docs_search; full docs pages not fetched.",
        }

    pages: List[Dict[str, Any]] = []
    seen_base_urls: set[str] = set()

    for url in urls:
        base_url = strip_fragment(url)
        if base_url in seen_base_urls:
            continue
        seen_base_urls.add(base_url)

        result = web_get_text(base_url, ttl_seconds=WEB_DOCS_CACHE_TTL_SECONDS, max_bytes=2_000_000)
        raw = result.get("text", "") if result.get("ok") else ""
        plain = html_to_text(raw)

        title = ""
        m = re.search(r"(?is)<title[^>]*>(.*?)</title>", raw)
        if m:
            title = clean_docs_snippet(html.unescape(re.sub(r"<[^>]+>", " ", m.group(1))))

        pages.append(
            {
                "requested_url": url,
                "source": base_url,
                "ok": result.get("ok"),
                "status": result.get("status"),
                "cache_hit": result.get("cache_hit"),
                "fetched_at": result.get("fetched_at"),
                "error": result.get("error"),
                "content_type": result.get("content_type"),
                "title": title,
                "content_excerpt": cap(plain, WEB_MAX_DOCS_PAGE_CHARS),
                "relevant_excerpts": excerpts_for_terms(plain, terms, max_excerpts=8),
            }
        )

    return {
        "name": "openclaw_docs_pages",
        "enabled": True,
        "urls": urls,
        "terms": terms,
        "pages": pages,
        "note": "Full docs pages were fetched from docs.openclaw.ai URLs returned by openclaw docs search.",
    }


def probe_openclaw_changelog_slice(state: OCFixState) -> Dict[str, Any]:
    if not is_web_enabled(state):
        return {
            "name": "openclaw_changelog_slice",
            "enabled": False,
            "skipped": "web disabled; use --web or OCFIX_ENABLE_WEB=1",
        }

    repo = OPENCLAW_GITHUB_REPO
    url = f"https://raw.githubusercontent.com/{repo}/main/CHANGELOG.md"
    result = web_get_text(url, ttl_seconds=WEB_CACHE_TTL_SECONDS, max_bytes=4_000_000)
    installed_versions = installed_openclaw_versions_from_observations(state)

    if not result.get("ok"):
        return {
            "name": "openclaw_changelog_slice",
            "enabled": True,
            "repo": repo,
            "source": url,
            "ok": result.get("ok"),
            "status": result.get("status"),
            "cache_hit": result.get("cache_hit"),
            "fetched_at": result.get("fetched_at"),
            "error": result.get("error"),
            "installed_versions": installed_versions,
        }

    changelog = result.get("text", "")
    terms = relevant_terms_for_text(state)
    sliced = slice_changelog_since_installed(changelog, installed_versions)

    return {
        "name": "openclaw_changelog_slice",
        "enabled": True,
        "repo": repo,
        "source": url,
        "ok": result.get("ok"),
        "status": result.get("status"),
        "cache_hit": result.get("cache_hit"),
        "fetched_at": result.get("fetched_at"),
        "error": result.get("error"),
        "installed_versions": installed_versions,
        "terms": terms,
        "top_version_headings": changelog_version_headings(changelog, 40),
        "slice": sliced,
        "relevant_lines": changelog_relevant_lines(changelog, terms),
        "total_chars": len(changelog),
    }


def probe_openclaw_github_pr_details(state: OCFixState) -> Dict[str, Any]:
    if not is_web_enabled(state):
        return {
            "name": "openclaw_github_pr_details",
            "enabled": False,
            "skipped": "web disabled; use --web or OCFIX_ENABLE_WEB=1",
        }

    repo = OPENCLAW_GITHUB_REPO
    numbers = pr_numbers_from_observations(state)

    if not numbers:
        return {
            "name": "openclaw_github_pr_details",
            "enabled": True,
            "repo": repo,
            "pr_numbers": [],
            "prs": [],
            "note": "No PR numbers available from openclaw_github_prs; PR details not fetched.",
        }

    prs: List[Dict[str, Any]] = []
    for number in numbers:
        details_url = f"https://api.github.com/repos/{repo}/pulls/{number}"
        files_url = f"https://api.github.com/repos/{repo}/pulls/{number}/files?per_page={WEB_MAX_PR_FILES}"

        details_result = web_get_json(details_url, ttl_seconds=WEB_ISSUES_CACHE_TTL_SECONDS)
        files_result = web_get_json(files_url, ttl_seconds=WEB_ISSUES_CACHE_TTL_SECONDS)

        details = None
        if details_result.get("ok") and isinstance(details_result.get("data"), dict):
            details = simplify_github_pr_details(details_result["data"])

        files: List[Dict[str, Any]] = []
        if files_result.get("ok") and isinstance(files_result.get("data"), list):
            files = [
                simplify_github_pr_file(item)
                for item in files_result.get("data", [])[:WEB_MAX_PR_FILES]
                if isinstance(item, dict)
            ]

        prs.append(
            {
                "number": number,
                "details_source": details_url,
                "files_source": files_url,
                "details_ok": details_result.get("ok"),
                "details_status": details_result.get("status"),
                "details_cache_hit": details_result.get("cache_hit"),
                "details_error": details_result.get("error"),
                "files_ok": files_result.get("ok"),
                "files_status": files_result.get("status"),
                "files_cache_hit": files_result.get("cache_hit"),
                "files_error": files_result.get("error"),
                "details": details,
                "files": files,
            }
        )

    return {
        "name": "openclaw_github_pr_details",
        "enabled": True,
        "repo": repo,
        "pr_numbers": numbers,
        "prs": prs,
        "note": "PR details and changed files/patch excerpts are fetched via GitHub API, not full raw diffs.",
    }


def probe_openclaw_registry_versions(state: OCFixState) -> Dict[str, Any]:
    if not is_web_enabled(state):
        return {
            "name": "openclaw_registry_versions",
            "enabled": False,
            "skipped": "web disabled; use --web or OCFIX_ENABLE_WEB=1",
        }

    package = OPENCLAW_NPM_PACKAGE
    url = f"https://registry.npmjs.org/{urllib.parse.quote(package, safe='@/')}"
    result = web_get_json(url, ttl_seconds=WEB_CACHE_TTL_SECONDS)

    installed_versions = installed_openclaw_versions_from_observations(state)

    if not result.get("ok") or not isinstance(result.get("data"), dict):
        return {
            "name": "openclaw_registry_versions",
            "enabled": True,
            "package": package,
            "source": url,
            "ok": result.get("ok"),
            "status": result.get("status"),
            "cache_hit": result.get("cache_hit"),
            "fetched_at": result.get("fetched_at"),
            "error": result.get("error"),
            "installed_versions": installed_versions,
        }

    data = result["data"]
    versions = data.get("versions", {}) if isinstance(data.get("versions"), dict) else {}
    dist_tags = data.get("dist-tags", {}) if isinstance(data.get("dist-tags"), dict) else {}
    time_map = data.get("time", {}) if isinstance(data.get("time"), dict) else {}

    include_versions = npm_versions_to_include(data, installed_versions)

    selected = {
        v: simplify_npm_version_meta(v, versions[v])
        for v in include_versions
        if v in versions and isinstance(versions[v], dict)
    }

    return {
        "name": "openclaw_registry_versions",
        "enabled": True,
        "package": package,
        "source": url,
        "ok": result.get("ok"),
        "status": result.get("status"),
        "cache_hit": result.get("cache_hit"),
        "fetched_at": result.get("fetched_at"),
        "installed_versions": installed_versions,
        "dist_tags": dist_tags,
        "selected_versions": selected,
        "publish_times": {v: time_map.get(v) for v in include_versions if v in time_map},
        "total_versions_seen": len(versions),
    }


UPSTREAM_PROBE_NAMES = {
    "openclaw_github_releases",
    "openclaw_registry_versions",
    "openclaw_changelog_slice",
    "openclaw_github_issues",
    "openclaw_github_issue_comments",
    "openclaw_github_prs",
    "openclaw_github_pr_details",
    "openclaw_docs_search",
    "openclaw_docs_pages",
}


def compact_upstream_observations_for_eval(state: OCFixState) -> List[Dict[str, Any]]:
    """
    Liefert kompakte Upstream-Beobachtungen für die Relevanzbewertung.
    Wichtig: nutzt compact_observation(), damit nicht die kompletten PR-Diffs/Docs-Seiten
    in den Evaluator-Prompt wandern.
    """
    result: List[Dict[str, Any]] = []

    for obs in state.get("observations", []) or []:
        if not isinstance(obs, dict):
            continue
        name = obs.get("name")
        if name in UPSTREAM_PROBE_NAMES:
            result.append(compact_observation(obs))

    return result


def probe_openclaw_upstream_relevance(state: OCFixState) -> Dict[str, Any]:
    """
    v0.4.5: LLM-basierte, aber rein read-only Upstream-Relevanzbewertung.

    Diese Probe ruft keine neuen Webquellen ab. Sie bewertet nur die bereits geladenen
    Upstream-Beobachtungen (Releases, npm Registry, Changelog, Issues, Kommentare,
    PRs, PR-Details, Docs-Suche und Docs-Seiten).
    """
    if not is_web_enabled(state):
        return {
            "name": "openclaw_upstream_relevance",
            "enabled": False,
            "skipped": "web disabled; use --web or OCFIX_ENABLE_WEB=1",
        }

    upstream_obs = compact_upstream_observations_for_eval(state)
    upstream_names = [obs.get("name") for obs in upstream_obs if isinstance(obs, dict)]

    if not upstream_obs:
        return {
            "name": "openclaw_upstream_relevance",
            "enabled": True,
            "skipped": "no upstream observations available to evaluate",
            "upstream_observation_names": [],
        }

    local_context = {
        "user_problem": state.get("user_problem"),
        "signature": state.get("signature", {}),
        "hypotheses": state.get("hypotheses", []),
        "ran_probes": state.get("ran_probes", []),
        "local_observation_names": [
            obs.get("name")
            for obs in state.get("observations", [])
            if isinstance(obs, dict) and obs.get("name") not in UPSTREAM_PROBE_NAMES
        ],
    }

    payload = {
        "local_context": local_context,
        "upstream_observation_names": upstream_names,
        "upstream_observations": upstream_obs,
    }

    system = """
Du bist ein strenger SRE-Upstream-Reviewer für OpenClaw-Diagnosen.
Du bewertest ausschließlich, ob bereits geladene Upstream-Informationen relevant für den lokalen Fehler sind.
Du rufst keine Webseiten ab, erfindest keine Releases, Issues, PRs oder Doku-Inhalte und führst keine Fixes aus.
Antworte ausschließlich als valides JSON.
"""

    user = f"""
Bewerte die Upstream-Relevanz für diese OpenClaw-Diagnose.

Daten:
{json.dumps(payload, ensure_ascii=False, default=str)[:WEB_UPSTREAM_EVAL_MAX_CHARS]}

Gib exakt JSON in dieser Form zurück:
{{
  "overall_relevance": "none|low|medium|high",
  "confidence": 0.0,
  "known_upstream_issue": true,
  "fixed_upstream": false,
  "upgrade_signal": "none|weak|medium|strong",
  "local_workaround_signal": "none|weak|medium|strong",
  "most_relevant_sources": [
    {{
      "source_type": "release|npm|changelog|issue|issue_comment|pr|docs|unknown",
      "title": "kurzer Titel oder Identifier",
      "url": "URL falls vorhanden, sonst leer",
      "relevance": "low|medium|high",
      "evidence": "konkreter kurzer Beleg aus den gelieferten Daten",
      "action_hint": "upgrade|local_workaround|wait|read_docs|investigate_more|none"
    }}
  ],
  "version_assessment": {{
    "installed_versions": [],
    "newer_versions_visible": [],
    "newer_version_may_help": null,
    "reason": "kurz"
  }},
  "docs_assessment": {{
    "useful_docs_found": false,
    "best_docs": [],
    "reason": "kurz"
  }},
  "caveats": [],
  "recommended_next_step": "ein klarer nächster Schritt"
}}

Regeln:
- Sei konservativ. Setze high nur, wenn ein Release/Issue/PR/Changelog/Doc wirklich stark passt.
- Eine neue Version allein ist kein Beweis für Relevanz.
- Lokale Evidenz bleibt primär. Upstream ist nur Zusatzkontext.
- Wenn keine klar passende Quelle gefunden wurde, overall_relevance=low oder none.
- Wenn PR/Changelog wahrscheinlich den Fehler behebt, erkläre kurz warum.
- Keine Shell-Befehle als ausgeführt darstellen.
"""

    evaluation = llm_json(
        system,
        user,
        label="openclaw_upstream_relevance",
        thread_id=state.get("thread_id"),
        required={
            "overall_relevance": str,
            "top_findings": list,
            "version_assessment": dict,
            "docs_assessment": dict,
            "caveats": list,
            "recommended_next_step": str,
        },
        enum_values={"overall_relevance": {"none", "low", "medium", "high"}},
    )

    return {
        "name": "openclaw_upstream_relevance",
        "enabled": True,
        "upstream_observation_names": upstream_names,
        "input_truncated_at_chars": WEB_UPSTREAM_EVAL_MAX_CHARS,
        "evaluation": evaluation,
    }
