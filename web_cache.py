from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict

from common import cap, safe_json_loads
from config import ALLOWED_WEB_HOSTS, GITHUB_TOKEN, WEB_CACHE_DIR, WEB_CACHE_TTL_SECONDS, WEB_MODE_DEFAULT, WEB_TIMEOUT_SECONDS

VALID_WEB_MODES = {"offline", "cached-only", "live"}
WEB_MODE_OVERRIDE: str | None = None


def normalize_web_mode(mode: str | None) -> str:
    value = (mode or WEB_MODE_OVERRIDE or os.environ.get("OCFIX_WEB_MODE") or WEB_MODE_DEFAULT or "live").strip().lower()
    if value not in VALID_WEB_MODES:
        return "live"
    return value


def set_web_mode_override(mode: str | None) -> None:
    global WEB_MODE_OVERRIDE
    WEB_MODE_OVERRIDE = normalize_web_mode(mode) if mode else None


def web_cache_path(method: str, url: str) -> Path:
    WEB_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(f"{method.upper()} {url}".encode("utf-8")).hexdigest()
    return WEB_CACHE_DIR / f"{key}.json"


def web_get_json(
    url: str,
    *,
    ttl_seconds: int = WEB_CACHE_TTL_SECONDS,
    timeout: int = WEB_TIMEOUT_SECONDS,
    mode: str | None = None,
) -> Dict[str, Any]:
    """
    Allowlist-basierter JSON-Fetch mit Cache.
    Kein freies Browsing: nur Hosts aus ALLOWED_WEB_HOSTS.
    """
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https":
        return {"ok": False, "url": url, "error": "only https URLs are allowed"}

    if parsed.netloc not in ALLOWED_WEB_HOSTS:
        return {"ok": False, "url": url, "error": f"host not allowed: {parsed.netloc}"}

    cache_file = web_cache_path("GET", url)
    now = time.time()
    web_mode = normalize_web_mode(mode)

    if cache_file.exists():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            fetched_at = float(cached.get("fetched_at_epoch", 0))
            if web_mode == "cached-only" or now - fetched_at <= ttl_seconds:
                cached["cache_hit"] = True
                cached["web_mode"] = web_mode
                cached["cache_stale"] = now - fetched_at > ttl_seconds
                return cached
        except Exception:
            pass

    if web_mode == "offline":
        return {"ok": False, "url": url, "web_mode": web_mode, "cache_hit": False, "error": "web mode is offline"}

    if web_mode == "cached-only":
        return {"ok": False, "url": url, "web_mode": web_mode, "cache_hit": False, "error": "cache miss in cached-only mode"}

    headers = {
        "Accept": "application/vnd.github+json" if parsed.netloc == "api.github.com" else "application/json",
        "User-Agent": "ocfix/0.5.5",
    }

    if parsed.netloc == "api.github.com" and GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"

    req = urllib.request.Request(url, headers=headers, method="GET")

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(2_000_000).decode("utf-8", errors="replace")
            payload = safe_json_loads(raw)
            result = {
                "ok": True,
                "url": url,
                "status": getattr(resp, "status", None),
                "web_mode": web_mode,
                "cache_hit": False,
                "fetched_at": dt.datetime.now().isoformat(timespec="seconds"),
                "fetched_at_epoch": now,
                "data": payload,
            }
    except urllib.error.HTTPError as e:
        body = e.read(8000).decode("utf-8", errors="replace") if hasattr(e, "read") else ""
        result = {
            "ok": False,
            "url": url,
            "status": e.code,
            "web_mode": web_mode,
            "cache_hit": False,
            "fetched_at": dt.datetime.now().isoformat(timespec="seconds"),
            "fetched_at_epoch": now,
            "error": str(e),
            "body_excerpt": cap(body, 4000),
        }
    except Exception as e:
        result = {
            "ok": False,
            "url": url,
            "web_mode": web_mode,
            "cache_hit": False,
            "fetched_at": dt.datetime.now().isoformat(timespec="seconds"),
            "fetched_at_epoch": now,
            "error": str(e),
        }

    try:
        cache_file.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    except Exception:
        pass

    return result


def web_get_text(
    url: str,
    *,
    ttl_seconds: int = WEB_CACHE_TTL_SECONDS,
    timeout: int = WEB_TIMEOUT_SECONDS,
    max_bytes: int = 4_000_000,
    mode: str | None = None,
) -> Dict[str, Any]:
    """
    Allowlist-basierter Text/HTML-Fetch mit Cache.
    Kein freies Browsing: nur Hosts aus ALLOWED_WEB_HOSTS.
    """
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https":
        return {"ok": False, "url": url, "error": "only https URLs are allowed"}

    if parsed.netloc not in ALLOWED_WEB_HOSTS:
        return {"ok": False, "url": url, "error": f"host not allowed: {parsed.netloc}"}

    cache_file = web_cache_path("GET_TEXT", url)
    now = time.time()
    web_mode = normalize_web_mode(mode)

    if cache_file.exists():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            fetched_at = float(cached.get("fetched_at_epoch", 0))
            if web_mode == "cached-only" or now - fetched_at <= ttl_seconds:
                cached["cache_hit"] = True
                cached["web_mode"] = web_mode
                cached["cache_stale"] = now - fetched_at > ttl_seconds
                return cached
        except Exception:
            pass

    if web_mode == "offline":
        return {"ok": False, "url": url, "web_mode": web_mode, "cache_hit": False, "error": "web mode is offline"}

    if web_mode == "cached-only":
        return {"ok": False, "url": url, "web_mode": web_mode, "cache_hit": False, "error": "cache miss in cached-only mode"}

    headers = {
        "Accept": "text/html, text/plain;q=0.9, */*;q=0.8",
        "User-Agent": "ocfix/0.5.5",
    }

    if parsed.netloc == "api.github.com" and GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"

    req = urllib.request.Request(url, headers=headers, method="GET")

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(max_bytes).decode("utf-8", errors="replace")
            result = {
                "ok": True,
                "url": url,
                "status": getattr(resp, "status", None),
                "web_mode": web_mode,
                "cache_hit": False,
                "fetched_at": dt.datetime.now().isoformat(timespec="seconds"),
                "fetched_at_epoch": now,
                "content_type": resp.headers.get("content-type"),
                "text": raw,
            }
    except urllib.error.HTTPError as e:
        body = e.read(8000).decode("utf-8", errors="replace") if hasattr(e, "read") else ""
        result = {
            "ok": False,
            "url": url,
            "status": e.code,
            "web_mode": web_mode,
            "cache_hit": False,
            "fetched_at": dt.datetime.now().isoformat(timespec="seconds"),
            "fetched_at_epoch": now,
            "error": str(e),
            "body_excerpt": cap(body, 4000),
        }
    except Exception as e:
        result = {
            "ok": False,
            "url": url,
            "web_mode": web_mode,
            "cache_hit": False,
            "fetched_at": dt.datetime.now().isoformat(timespec="seconds"),
            "fetched_at_epoch": now,
            "error": str(e),
        }

    try:
        cache_file.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    except Exception:
        pass

    return result


def html_to_text(raw: str) -> str:
    text = raw or ""
    text = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", text)
    text = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", text)
    text = re.sub(r"(?is)<!--.*?-->", " ", text)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(?:p|div|section|article|li|h[1-6]|tr)>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()
