from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Dict

from common import run_cmd
from config import DEFAULT_MODEL, EMBEDDING_MODEL, OLLAMA_BASE_URL
from rag.index import normalize_ollama_base_url
from state import state_as_text


def ollama_base_url() -> str:
    return normalize_ollama_base_url(OLLAMA_BASE_URL) or "http://127.0.0.1:11434"


def probe_ollama_versions(state: dict[str, Any]) -> Dict[str, Any]:
    return {
        "name": "ollama_versions",
        "results": [
            run_cmd(["ollama", "--version"], timeout=8),
            run_cmd(["which", "-a", "ollama"], timeout=8),
        ],
    }


def probe_ollama_status(state: dict[str, Any]) -> Dict[str, Any]:
    return {
        "name": "ollama_status",
        "base_url": ollama_base_url(),
        "results": [
            run_cmd(["ollama", "list"], timeout=12),
            run_cmd(["systemctl", "--user", "status", "ollama.service", "--no-pager"], timeout=8),
            run_cmd(["systemctl", "status", "ollama.service", "--no-pager"], timeout=8),
        ],
    }


def probe_ollama_tags(state: dict[str, Any]) -> Dict[str, Any]:
    url = f"{ollama_base_url()}/api/tags"
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "ocfix/0.5.5"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = resp.read(1_000_000).decode("utf-8", errors="replace")
            data = json.loads(raw)
            models = data.get("models", []) if isinstance(data, dict) else []
            return {
                "name": "ollama_tags",
                "ok": True,
                "url": url,
                "status": getattr(resp, "status", None),
                "models": models,
                "model_names": [str(model.get("name")) for model in models if isinstance(model, dict)],
            }
    except urllib.error.URLError as e:
        return {
            "name": "ollama_tags",
            "ok": False,
            "url": url,
            "error": str(e),
            "hint": "Pruefe, ob Ollama laeuft und OCFIX_OLLAMA_BASE_URL/OLLAMA_HOST stimmt.",
        }
    except Exception as e:
        return {
            "name": "ollama_tags",
            "ok": False,
            "url": url,
            "error": str(e),
        }


def infer_ollama_model(state: dict[str, Any]) -> str:
    text = state_as_text(state)
    for model in [DEFAULT_MODEL, EMBEDDING_MODEL]:
        if model and model in text:
            return model
    if DEFAULT_MODEL:
        return DEFAULT_MODEL
    return EMBEDDING_MODEL


def probe_ollama_model_check(state: dict[str, Any]) -> Dict[str, Any]:
    expected = str(state.get("ollama_model") or infer_ollama_model(state))
    tags = probe_ollama_tags(state)
    names = [str(name) for name in tags.get("model_names", [])]
    installed = expected in names
    return {
        "name": "ollama_model_check",
        "expected_model": expected,
        "installed": installed,
        "available_models": names,
        "tags_ok": bool(tags.get("ok")),
        "tags_error": tags.get("error"),
        "hint": None if installed else f"Pruefe: ollama pull {expected}",
    }
