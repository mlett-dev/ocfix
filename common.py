from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

import typer

from config import (
    DEFAULT_MODEL,
    ENABLE_RAG_DEFAULT,
    ENABLE_WEB_DEFAULT,
    MAX_CHARS_PER_PROBE,
    OCFIX_SCAN_ROOTS,
    RAG_AUTO_INDEX_SOURCES,
    REPORT_DIR,
    TRACE_DIR,
    TRACE_LLM,
    TRACE_MAX_CHARS,
)
from ocfix_types import OCFixState

SECRET_ASSIGNMENT_RE = re.compile(
    r"(?i)([\"']?)(token|secret[_-]?key|secret|password|passwd|api[_-]?key|access[_-]?key|private[_-]?key)\1\s*(?::|=>|=)\s*([\"']?)([^\"'\s,}]+)\3"
)
BEARER_RE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+")
AUTHORIZATION_RE = re.compile(r"(?i)\bauthorization\s*[:=]\s*([^\n,}]+)")
URL_CREDENTIALS_RE = re.compile(r"([a-z][a-z0-9+.-]*://)([^/\s:@]+):([^/\s@]+)@([^/\s]+)", re.I)
PEM_PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
    re.S,
)


def redact(text: str) -> str:
    redacted = str(text or "")
    redacted = PEM_PRIVATE_KEY_RE.sub("<REDACTED_PRIVATE_KEY>", redacted)
    redacted = URL_CREDENTIALS_RE.sub(lambda m: f"{m.group(1)}<REDACTED>@{m.group(4)}", redacted)
    redacted = AUTHORIZATION_RE.sub(
        lambda m: m.group(0) if m.group(1).strip().lower().startswith("bearer ") else "Authorization=<REDACTED>",
        redacted,
    )
    redacted = BEARER_RE.sub("Bearer <REDACTED>", redacted)
    return SECRET_ASSIGNMENT_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}{m.group(1)}=<REDACTED>", redacted)


def cap(text: str, limit: int = MAX_CHARS_PER_PROBE) -> str:
    text = redact(text or "")
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n\n... [truncated: {len(text) - limit} chars hidden]"


def trace_path(thread_id: Optional[str]) -> Path:
    TRACE_DIR.mkdir(parents=True, exist_ok=True)
    safe_thread = slugify(thread_id or "no-thread")
    today = dt.datetime.now().strftime("%Y%m%d")
    return TRACE_DIR / f"{today}-{safe_thread}.jsonl"


def trace_event(thread_id: Optional[str], kind: str, payload: Dict[str, Any]) -> None:
    if not TRACE_LLM:
        return

    TRACE_DIR.mkdir(parents=True, exist_ok=True)

    event = {
        "ts": dt.datetime.now().isoformat(timespec="seconds"),
        **payload,
        "kind": kind,
        "model": DEFAULT_MODEL,
    }

    # Grobe Secret-Redaction + Größenlimit
    text = json.dumps(event, ensure_ascii=False, default=str)
    text = cap(text, TRACE_MAX_CHARS)

    with trace_path(thread_id).open("a", encoding="utf-8") as f:
        f.write(text + "\n")


def read_report_file(path: Path) -> str:
    if not path.exists():
        raise typer.BadParameter(f"Report nicht gefunden: {path}")

    if not path.is_file():
        raise typer.BadParameter(f"Pfad ist keine Datei: {path}")

    return path.read_text(encoding="utf-8", errors="replace")


def latest_report_path() -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    reports = sorted(REPORT_DIR.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)

    if not reports:
        raise typer.BadParameter(f"Keine Reports gefunden in {REPORT_DIR}")

    return reports[0]


def is_web_enabled(state: Optional[OCFixState] = None) -> bool:
    state = state or {}
    return bool(state.get("enable_web", ENABLE_WEB_DEFAULT))


def is_rag_enabled(state: Optional[OCFixState] = None) -> bool:
    state = state or {}
    return bool(state.get("enable_rag", ENABLE_RAG_DEFAULT))


def is_rag_auto_index_enabled(state: Optional[OCFixState] = None) -> bool:
    state = state or {}
    return bool(state.get("rag_auto_index", False))


def rag_auto_index_sources(state: Optional[OCFixState] = None) -> List[str]:
    state = state or {}
    sources = state.get("rag_auto_index_sources", []) or parse_csv(RAG_AUTO_INDEX_SOURCES)
    return [s.strip() for s in sources if str(s).strip()]


def safe_json_loads(text: str) -> Any:
    try:
        return json.loads(text)
    except Exception as e:
        return {"_parse_error": str(e), "_raw_excerpt": cap(text, 4000)}


def run_cmd(argv: List[str], timeout: int = 15, cwd: Optional[Path] = None) -> Dict[str, Any]:
    try:
        p = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(cwd) if cwd else None,
        )
        return {
            "cmd": argv,
            "cwd": str(cwd) if cwd else None,
            "returncode": p.returncode,
            "stdout": cap(p.stdout),
            "stderr": cap(p.stderr),
        }
    except FileNotFoundError:
        return {
            "cmd": argv,
            "cwd": str(cwd) if cwd else None,
            "error": "command not found",
        }
    except subprocess.TimeoutExpired as e:
        return {
            "cmd": argv,
            "cwd": str(cwd) if cwd else None,
            "error": f"timeout after {timeout}s",
            "stdout": cap(e.stdout or ""),
            "stderr": cap(e.stderr or ""),
        }


def read_text(path: Path, limit: int = 30000) -> str:
    try:
        if path.stat().st_size > 2_000_000:
            return f"[skipped large file: {path.stat().st_size} bytes]"
        return cap(path.read_text(errors="replace")[:limit])
    except Exception as e:
        return f"[read error: {e}]"


def tail_text(path: Path, n: int = 120) -> str:
    try:
        lines = path.read_text(errors="replace").splitlines()
        return cap("\n".join(lines[-n:]))
    except Exception as e:
        return f"[read error: {e}]"


def parse_csv(value: Optional[str]) -> List[str]:
    if not value:
        return []
    return [x.strip() for x in value.split(",") if x.strip()]


def configured_scan_roots(state: Optional[OCFixState] = None) -> List[Path]:
    state = state or {}
    raw_roots = state.get("scan_roots", []) or parse_csv(OCFIX_SCAN_ROOTS)
    roots = []
    for raw in raw_roots:
        path = Path(str(raw)).expanduser().resolve()
        if path not in roots:
            roots.append(path)
    return roots


def is_path_under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def filter_allowed_scan_roots(roots: List[Path], state: Optional[OCFixState] = None) -> List[Path]:
    allowed = configured_scan_roots(state)
    if not allowed:
        return roots
    return [root for root in roots if any(is_path_under(root, allowed_root) for allowed_root in allowed)]


def profile_to_state_dir(profile: str) -> Path:
    """
    OpenClaw default profile liegt in ~/.openclaw.
    Profil 'public' liegt typischerweise in ~/.openclaw-public.
    """
    profile = profile.strip()

    if profile in ("", "default"):
        return Path.home() / ".openclaw"

    return Path.home() / f".openclaw-{profile}"


def default_openclaw_profiles() -> List[str]:
    profiles = parse_csv(os.environ.get("OCFIX_OPENCLAW_PROFILES"))

    if profiles:
        return profiles

    # Sinnvoller Default für dein Setup.
    return ["default", "public"]


def discover_openclaw_state_dirs() -> List[Path]:
    """
    Fallback/Auto-Discovery:
    Findet ~/.openclaw, ~/.openclaw-public, ~/.openclaw-foo usw.
    """
    dirs = [p for p in Path.home().glob(".openclaw*") if p.is_dir()]

    dirs.sort(key=lambda p: str(p))
    return dirs


def openclaw_state_dirs(state: Optional[OCFixState] = None) -> List[Path]:
    state = state or {}

    explicit_dirs = []
    for p in state.get("openclaw_state_dirs", []) or []:
        explicit_dirs.append(str(p))
    if not explicit_dirs:
        explicit_dirs.extend(parse_csv(os.environ.get("OCFIX_OPENCLAW_STATE_DIRS")))

    if explicit_dirs:
        result = []
        for raw in explicit_dirs:
            p = Path(raw).expanduser()
            if p.is_dir() and p not in result:
                result.append(p)
        return result

    profiles = list(state.get("openclaw_profiles", []) or [])
    if not profiles:
        profiles = default_openclaw_profiles()

    result: List[Path] = []

    for profile in profiles:
        p = profile_to_state_dir(profile)
        if p.is_dir() and p not in result:
            result.append(p)

    # Zusätzlich Auto-Discovery, damit neue Profile nicht übersehen werden.
    for p in discover_openclaw_state_dirs():
        if p not in result:
            result.append(p)

    return result


def latest_session_files(state: Optional[OCFixState] = None) -> List[Path]:
    files: List[Path] = []

    for base in openclaw_state_dirs(state):
        files.extend(base.glob("agents/*/sessions/*.jsonl"))

    files = [p for p in files if p.is_file()]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return files[:6]


def slugify(text: str) -> str:
    text = re.sub(r"[^a-zA-Z0-9äöüÄÖÜß._-]+", "-", text.strip()).strip("-").lower()
    return text[:70] or "diagnose"
