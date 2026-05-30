from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

from actions import read_audit_events
from config import ACTIONS_DIR, RAG_DB_PATH, REPORT_DIR, RULES_DIR
from rag.index import rag_stats
from rules import load_rules


def file_summary(path: Path) -> dict[str, Any]:
    return {
        "path": str(path),
        "modified_at": dt.datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds"),
        "bytes": path.stat().st_size,
    }


def recent_files(pattern: str, *, limit: int = 5) -> list[dict[str, Any]]:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    paths = sorted(REPORT_DIR.glob(pattern), key=lambda path: path.stat().st_mtime, reverse=True)
    return [file_summary(path) for path in paths[:limit] if path.is_file()]


def safe_rag_stats() -> dict[str, Any]:
    if not RAG_DB_PATH.exists():
        return {
            "db_path": str(RAG_DB_PATH),
            "exists": False,
            "documents": 0,
            "chunks": 0,
            "by_source": [],
        }
    try:
        return {"exists": True, **rag_stats()}
    except Exception as e:
        return {
            "db_path": str(RAG_DB_PATH),
            "exists": True,
            "error": str(e),
        }


def rule_status() -> dict[str, Any]:
    rules = load_rules()
    invalid = [rule for rule in rules if rule.get("_error")]
    active = [rule for rule in rules if not rule.get("_error")]
    return {
        "rules_dir": str(RULES_DIR),
        "active_count": len(active),
        "invalid_count": len(invalid),
        "ids": [str(rule.get("id", "unknown")) for rule in active],
        "invalid": [{"id": rule.get("id"), "path": rule.get("_path"), "error": rule.get("_error")} for rule in invalid],
    }


def build_status_report(*, limit: int = 5) -> dict[str, Any]:
    reports = recent_files("*.md", limit=limit)
    report_json = recent_files("*.report.json", limit=limit)
    fix_plans = recent_files("*.fix-plan.json", limit=limit)
    actions = read_audit_events(limit=limit)
    return {
        "schema_version": "ocfix.status.v1",
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "reports_dir": str(REPORT_DIR),
        "actions_dir": str(ACTIONS_DIR),
        "recent_reports": reports,
        "recent_report_json": report_json,
        "recent_fix_plans": fix_plans,
        "rag": safe_rag_stats(),
        "rules": rule_status(),
        "recent_actions": actions,
    }
