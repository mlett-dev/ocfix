from __future__ import annotations

from pathlib import Path
from typing import Any

DEFAULT_TARGETS = {"openclaw", "ollama", "nextcloud", "matrix", "anytype"}


def set_env_value(lines: list[str], key: str, value: str) -> list[str]:
    prefix = f"{key}="
    replacement = f"{key}={value}"
    updated = False
    result: list[str] = []
    for line in lines:
        if line.startswith(prefix):
            result.append(replacement)
            updated = True
        else:
            result.append(line)
    if not updated:
        result.append(replacement)
    return result


def build_env_text(
    template_text: str,
    *,
    home: str | None = None,
    target: str | None = None,
    profiles: str | None = None,
    state_dirs: str | None = None,
    fixture_dir: str | None = None,
    enable_web: bool | None = None,
    enable_rag: bool | None = None,
) -> str:
    lines = template_text.splitlines()
    updates = {
        "OCFIX_HOME": home,
        "OCFIX_TARGET": target,
        "OCFIX_OPENCLAW_PROFILES": profiles,
        "OCFIX_OPENCLAW_STATE_DIRS": state_dirs,
        "OCFIX_FIXTURE_DIR": fixture_dir,
        "OCFIX_ENABLE_WEB": None if enable_web is None else ("1" if enable_web else "0"),
        "OCFIX_ENABLE_RAG": None if enable_rag is None else ("1" if enable_rag else "0"),
    }
    for key, value in updates.items():
        if value is not None:
            lines = set_env_value(lines, key, value)
    return "\n".join(lines).rstrip() + "\n"


def runtime_dirs_for_home(home: str) -> list[Path]:
    root = Path(home).expanduser()
    return [
        root,
        root / "reports",
        root / "actions",
        root / "state",
        root / "traces",
        root / "web-cache",
        root / "verifications",
        root / "rule-candidates",
    ]


def initialize_env(
    *,
    env_path: Path,
    template_path: Path,
    force: bool = False,
    home: str = "~/ai/ocfix",
    target: str = "openclaw",
    profiles: str = "default,public",
    state_dirs: str = "",
    fixture_dir: str = "",
    enable_web: bool = False,
    enable_rag: bool = False,
) -> dict[str, Any]:
    if target not in DEFAULT_TARGETS:
        raise ValueError(f"Unsupported target: {target}. Expected one of: {', '.join(sorted(DEFAULT_TARGETS))}")
    if not template_path.is_file():
        raise FileNotFoundError(f"Template not found: {template_path}")
    if env_path.exists() and not force:
        return {
            "status": "skipped",
            "env_path": str(env_path),
            "reason": "env file already exists; pass --force to overwrite",
            "created_runtime_dirs": [],
        }

    template = template_path.read_text(encoding="utf-8")
    env_text = build_env_text(
        template,
        home=home,
        target=target,
        profiles=profiles,
        state_dirs=state_dirs,
        fixture_dir=fixture_dir,
        enable_web=enable_web,
        enable_rag=enable_rag,
    )
    env_path.write_text(env_text, encoding="utf-8")

    created_dirs = []
    for path in runtime_dirs_for_home(home):
        path.mkdir(parents=True, exist_ok=True)
        created_dirs.append(str(path))

    return {
        "status": "created" if not force else "written",
        "env_path": str(env_path),
        "target": target,
        "home": home,
        "profiles": profiles,
        "state_dirs": state_dirs,
        "fixture_dir": fixture_dir,
        "enable_web": enable_web,
        "enable_rag": enable_rag,
        "created_runtime_dirs": created_dirs,
    }
