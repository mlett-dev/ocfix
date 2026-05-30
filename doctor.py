from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path
from typing import Any

from common import openclaw_state_dirs
from config import (
    ACTIONS_DIR,
    APP_ROOT,
    DB_PATH,
    DEFAULT_MODEL,
    ENABLE_RAG_DEFAULT,
    ENABLE_WEB_DEFAULT,
    OCFIX_FIXTURE_DIR,
    OCFIX_NPM_ROOT,
    OCFIX_OPENCLAW_PACKAGE_DIR,
    RAG_DB_PATH,
    REPORT_DIR,
    RULES_DIR,
    TRACE_DIR,
    WEB_CACHE_DIR,
)
from ocfix_types import OCFixState

REQUIRED_MODULES = {
    "langchain_core": "langchain-core",
    "langgraph": "langgraph",
    "yaml": "PyYAML",
    "rich": "rich",
    "typer": "typer",
}

OPTIONAL_COMMANDS = ["ollama", "node", "npm", "openclaw"]


def check_status(ok: bool, *, warning: bool = False) -> str:
    if ok:
        return "ok"
    if warning:
        return "warning"
    return "fail"


def module_check(import_name: str, package_name: str) -> dict[str, Any]:
    found = importlib.util.find_spec(import_name) is not None
    return {
        "name": package_name,
        "import_name": import_name,
        "status": check_status(found),
        "ok": found,
        "hint": None if found else "Install project dependencies with .venv/bin/python -m pip install -e '.[dev]'",
    }


def command_check(command: str) -> dict[str, Any]:
    path = shutil.which(command)
    return {
        "name": command,
        "path": path,
        "status": check_status(bool(path), warning=True),
        "ok": bool(path),
        "required": False,
    }


def path_check(path: Path, *, required: bool, should_exist: bool = True) -> dict[str, Any]:
    exists = path.exists()
    ok = exists if should_exist else True
    return {
        "path": str(path),
        "exists": exists,
        "required": required,
        "status": check_status(ok, warning=not required),
    }


def build_doctor_report(state: OCFixState | None = None) -> dict[str, Any]:
    state = state or {}
    python_ok = sys.version_info >= (3, 12)
    modules = [module_check(import_name, package_name) for import_name, package_name in REQUIRED_MODULES.items()]
    commands = [command_check(command) for command in OPTIONAL_COMMANDS]
    runtime_paths = [
        path_check(APP_ROOT, required=True),
        path_check(REPORT_DIR, required=False),
        path_check(ACTIONS_DIR, required=False),
        path_check(DB_PATH.parent, required=False),
        path_check(RAG_DB_PATH.parent, required=False),
        path_check(RULES_DIR, required=True),
        path_check(TRACE_DIR, required=False),
        path_check(WEB_CACHE_DIR, required=False),
    ]
    configured_openclaw_dirs = openclaw_state_dirs(state)
    configured_paths = [
        {
            "name": "openclaw_state_dirs",
            "paths": [str(path) for path in configured_openclaw_dirs],
            "status": check_status(bool(configured_openclaw_dirs), warning=True),
            "hint": None if configured_openclaw_dirs else "Set --state-dirs or OCFIX_OPENCLAW_STATE_DIRS for real OpenClaw checks.",
        },
        {
            "name": "OCFIX_FIXTURE_DIR",
            "path": OCFIX_FIXTURE_DIR,
            "status": check_status(not OCFIX_FIXTURE_DIR or Path(OCFIX_FIXTURE_DIR).expanduser().is_dir(), warning=True),
        },
        {
            "name": "OCFIX_NPM_ROOT",
            "path": OCFIX_NPM_ROOT,
            "status": check_status(not OCFIX_NPM_ROOT or Path(OCFIX_NPM_ROOT).expanduser().is_dir(), warning=True),
        },
        {
            "name": "OCFIX_OPENCLAW_PACKAGE_DIR",
            "path": OCFIX_OPENCLAW_PACKAGE_DIR,
            "status": check_status(
                not OCFIX_OPENCLAW_PACKAGE_DIR or Path(OCFIX_OPENCLAW_PACKAGE_DIR).expanduser().is_dir(),
                warning=True,
            ),
        },
    ]
    privacy = {
        "web_enabled_by_default": ENABLE_WEB_DEFAULT,
        "rag_enabled_by_default": ENABLE_RAG_DEFAULT,
        "trace_dir": str(TRACE_DIR),
        "web_cache_dir": str(WEB_CACHE_DIR),
        "status": "warning" if ENABLE_WEB_DEFAULT else "ok",
        "notes": [
            "Web access is opt-in by default when OCFIX_ENABLE_WEB=0.",
            "Reports, traces, actions, state and web-cache are local runtime artifacts.",
            "Secret redaction is a baseline safeguard, not a formal privacy guarantee.",
        ],
    }

    sections = {
        "python": {
            "version": sys.version.split()[0],
            "executable": sys.executable,
            "status": check_status(python_ok),
            "required": ">=3.12",
        },
        "modules": modules,
        "commands": commands,
        "runtime_paths": runtime_paths,
        "configured_paths": configured_paths,
        "privacy": privacy,
        "models": {
            "chat_model": DEFAULT_MODEL,
            "ollama_installed": any(command["name"] == "ollama" and command["ok"] for command in commands),
            "status": "ok" if any(command["name"] == "ollama" and command["ok"] for command in commands) else "warning",
        },
    }
    hard_failures = []
    warnings = []

    if not python_ok:
        hard_failures.append("python")
    hard_failures.extend(module["name"] for module in modules if module["status"] == "fail")
    warnings.extend(command["name"] for command in commands if command["status"] == "warning")
    warnings.extend(item["name"] for item in configured_paths if item["status"] == "warning")
    warnings.extend(str(item["path"]) for item in runtime_paths if item["status"] == "warning")
    if privacy["status"] == "warning":
        warnings.append("privacy:web-enabled-default")

    if hard_failures:
        status = "fail"
    elif warnings:
        status = "warning"
    else:
        status = "ok"

    return {
        "schema_version": "ocfix.doctor.v1",
        "status": status,
        "hard_failures": hard_failures,
        "warnings": warnings,
        **sections,
    }
