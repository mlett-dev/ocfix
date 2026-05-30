from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from common import (
    cap,
    default_openclaw_profiles,
    filter_allowed_scan_roots,
    latest_session_files,
    openclaw_state_dirs,
    read_text,
    redact,
    run_cmd,
    tail_text,
)
from config import OCFIX_NPM_ROOT, OCFIX_OPENCLAW_PACKAGE_DIR
from ocfix_types import OCFixState
from state import build_search_terms, infer_npm_package


def path_from_state_or_env(
    state: Optional[OCFixState], state_key: str, env_key: str, config_value: Optional[str]
) -> Optional[Path]:
    raw = None
    if state:
        raw = state.get(state_key)
    raw = raw or config_value or os.environ.get(env_key)
    if not raw:
        return None

    path = Path(str(raw)).expanduser()
    return path if path.is_dir() else None


def npm_root_dir(state: Optional[OCFixState] = None) -> Optional[Path]:
    return path_from_state_or_env(state, "npm_root", "OCFIX_NPM_ROOT", OCFIX_NPM_ROOT)


def configured_openclaw_package_dir(state: Optional[OCFixState] = None) -> Optional[Path]:
    return path_from_state_or_env(
        state,
        "openclaw_package_dir",
        "OCFIX_OPENCLAW_PACKAGE_DIR",
        OCFIX_OPENCLAW_PACKAGE_DIR,
    )


def npm_openclaw_dir(state: Optional[OCFixState] = None) -> Optional[Path]:
    configured = configured_openclaw_package_dir(state)
    if configured:
        return configured

    configured_root = npm_root_dir(state)
    if configured_root:
        p = configured_root / "openclaw"
        return p if p.exists() else None

    r = run_cmd(["npm", "root", "-g"], timeout=8)
    lines = (r.get("stdout") or "").strip().splitlines()
    if not lines:
        return None
    p = Path(lines[0]) / "openclaw"
    return p if p.exists() else None


def probe_versions(state: OCFixState) -> Dict[str, Any]:
    profiles = state.get("openclaw_profiles", []) or default_openclaw_profiles()

    cmds = [
        ["openclaw", "--version"],
    ]

    for profile in profiles:
        if profile in ("", "default"):
            continue
        cmds.append(["openclaw", "--profile", profile, "--version"])

    cmds.extend(
        [
            ["node", "-v"],
            ["npm", "-v"],
            ["which", "-a", "openclaw"],
            ["which", "-a", "node"],
            ["which", "-a", "npm"],
            ["npm", "root", "-g"],
        ]
    )

    return {
        "name": "versions",
        "profiles": profiles,
        "state_dirs": [str(p) for p in openclaw_state_dirs(state)],
        "results": [run_cmd(c, timeout=8) for c in cmds],
    }


def openclaw_gateway_service_names(state: OCFixState) -> List[str]:
    profiles = state.get("openclaw_profiles", []) or default_openclaw_profiles()
    names: List[str] = []

    for profile in profiles:
        profile = str(profile).strip()
        if profile in ("", "default"):
            name = "openclaw-gateway.service"
        elif re.match(r"^[A-Za-z0-9_.-]+$", profile):
            name = f"openclaw-gateway-{profile}.service"
        else:
            continue

        if name not in names:
            names.append(name)

    if "openclaw-gateway.service" not in names:
        names.insert(0, "openclaw-gateway.service")

    return names


def probe_services(state: OCFixState) -> Dict[str, Any]:
    service_names = openclaw_gateway_service_names(state)
    cmds: List[List[str]] = []

    for service_name in service_names:
        cmds.extend(
            [
                ["systemctl", "status", service_name, "--no-pager"],
                ["systemctl", "--user", "status", service_name, "--no-pager"],
                ["journalctl", "-u", service_name, "-n", "180", "--no-pager"],
                ["journalctl", "--user", "-u", service_name, "-n", "180", "--no-pager"],
            ]
        )

    return {
        "name": "services",
        "service_names": service_names,
        "results": [run_cmd(c, timeout=12) for c in cmds],
    }


def probe_recent_sessions(state: OCFixState) -> Dict[str, Any]:
    return {
        "name": "recent_sessions",
        "files": [{"path": str(p), "tail": tail_text(p, 120)} for p in latest_session_files(state)],
    }


def probe_configs(state: OCFixState) -> Dict[str, Any]:
    patterns = [
        "openclaw.json",
        "openclaw.yaml",
        "openclaw.yml",
        "config*.json",
        "config*.yaml",
        "config*.yml",
        "agents*.json",
        "agents*.yaml",
        "agents*.yml",
        "gateway*.json",
        "gateway*.yaml",
        "gateway*.yml",
    ]

    found: List[Path] = []
    for base in openclaw_state_dirs(state):
        if not base.is_dir():
            continue
        for pat in patterns:
            found.extend(base.glob(pat))
            found.extend(base.glob(f"**/{pat}"))

    unique = []
    seen = set()
    for p in found:
        if p.is_file() and p not in seen:
            seen.add(p)
            unique.append(p)

    unique = sorted(unique, key=lambda p: str(p))[:20]

    return {
        "name": "configs",
        "state_dirs": [str(p) for p in openclaw_state_dirs(state)],
        "files": [{"path": str(p), "content": read_text(p, 25000)} for p in unique],
    }


def _get_path(data: Any, path: str) -> tuple[bool, Any]:
    cur = data
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return False, None
        cur = cur[part]
    return True, cur


def _safe_media_model_summary(model: Any) -> Dict[str, Any]:
    if not isinstance(model, dict):
        return {"type": type(model).__name__}

    return {
        key: model.get(key)
        for key in [
            "type",
            "provider",
            "model",
            "capabilities",
            "timeoutSeconds",
            "maxChars",
            "maxBytes",
        ]
        if key in model
    }


def probe_openclaw_media_image_config(state: OCFixState) -> Dict[str, Any]:
    files: List[Dict[str, Any]] = []

    for base in openclaw_state_dirs(state):
        path = base / "openclaw.json"
        item: Dict[str, Any] = {
            "path": str(path),
            "exists": path.is_file(),
        }
        if not path.is_file():
            item.update(
                {
                    "parse_ok": False,
                    "status": "missing_file",
                    "missing_paths": ["openclaw.json"],
                }
            )
            files.append(item)
            continue

        try:
            data = json.loads(path.read_text(errors="replace"))
        except Exception as e:
            item.update(
                {
                    "parse_ok": False,
                    "status": "parse_error",
                    "error": str(e),
                    "missing_paths": [],
                }
            )
            files.append(item)
            continue

        missing_paths: List[str] = []
        image_present, image_cfg = _get_path(data, "tools.media.image")
        image_enabled = None
        timeout_seconds = None
        max_chars = None
        max_bytes = None
        models: List[Dict[str, Any]] = []

        if not image_present:
            missing_paths.append("tools.media.image")
        elif not isinstance(image_cfg, dict):
            missing_paths.append("tools.media.image")
        else:
            image_enabled = image_cfg.get("enabled")
            timeout_seconds = image_cfg.get("timeoutSeconds")
            max_chars = image_cfg.get("maxChars")
            max_bytes = image_cfg.get("maxBytes")
            raw_models = image_cfg.get("models")
            if isinstance(raw_models, list):
                models = [_safe_media_model_summary(model) for model in raw_models[:8]]
            else:
                missing_paths.append("tools.media.image.models")
            if image_enabled is not True:
                missing_paths.append("tools.media.image.enabled")

        image_model_present, image_model = _get_path(data, "agents.defaults.imageModel")
        if not image_model_present:
            missing_paths.append("agents.defaults.imageModel")

        if not image_present:
            status = "missing_image_config"
        elif image_enabled is not True:
            status = "disabled"
        elif not models:
            status = "missing_model"
        else:
            status = "ok"

        item.update(
            {
                "parse_ok": True,
                "status": status,
                "missing_paths": missing_paths,
                "tools_media_image_present": bool(image_present and isinstance(image_cfg, dict)),
                "enabled": image_enabled,
                "timeout_seconds": timeout_seconds,
                "max_chars": max_chars,
                "max_bytes": max_bytes,
                "models": models,
                "agents_default_image_model_present": image_model_present,
                "agents_default_image_model": image_model if isinstance(image_model, str) else None,
            }
        )
        files.append(item)

    statuses = [str(f.get("status")) for f in files]
    if any(status in {"missing_image_config", "disabled", "missing_model", "parse_error"} for status in statuses):
        overall_status = "needs_attention"
    elif files:
        overall_status = "ok"
    else:
        overall_status = "no_state_dirs"

    return {
        "name": "openclaw_media_image_config",
        "state_dirs": [str(p) for p in openclaw_state_dirs(state)],
        "overall_status": overall_status,
        "files": files,
    }


def probe_npm_package(state: OCFixState) -> Dict[str, Any]:
    oc = npm_openclaw_dir(state)
    if not oc:
        return {"name": "npm_package", "error": "global openclaw package not found"}

    package_json = oc / "package.json"
    root = npm_root_dir(state)
    npm_ls_openclaw = (
        {
            "cmd": ["npm", "ls", "-g", "openclaw", "--depth=1"],
            "cwd": str(root),
            "skipped": "using configured npm_root fixture/path",
        }
        if root
        else run_cmd(["npm", "ls", "-g", "openclaw", "--depth=1"], timeout=20)
    )

    return {
        "name": "npm_package",
        "openclaw_dir": str(oc),
        "package_json": read_text(package_json, 60000) if package_json.exists() else "package.json missing",
        "npm_ls_openclaw": npm_ls_openclaw,
    }


def safe_read_process_environ(pid: str) -> Dict[str, Any]:
    path = Path("/proc") / pid / "environ"

    allowed_prefixes = (
        "PATH=",
        "NODE",
        "NPM",
        "OPENCLAW",
        "OLLAMA",
        "HOME=",
        "USER=",
        "SHELL=",
        "PWD=",
    )

    try:
        raw = path.read_bytes().replace(b"\x00", b"\n").decode(errors="replace")
        lines = []

        for line in raw.splitlines():
            if line.startswith(allowed_prefixes):
                lines.append(redact(line))

        return {
            "pid": pid,
            "env_subset": lines[:80],
        }
    except Exception as e:
        return {
            "pid": pid,
            "error": str(e),
        }


def search_file(path: Path, terms: List[str]) -> List[Dict[str, Any]]:
    hits: List[Dict[str, Any]] = []

    try:
        if not path.is_file() or path.stat().st_size > 2_000_000:
            return hits

        lines = path.read_text(errors="replace").splitlines()

        for i, line in enumerate(lines):
            low = line.lower()
            matched = [t for t in terms if t.lower() in low]

            if not matched:
                continue

            start = max(0, i - 2)
            end = min(len(lines), i + 3)

            hits.append(
                {
                    "path": str(path),
                    "line": i + 1,
                    "matched": matched[:4],
                    "context": cap(
                        "\n".join(f"{j + 1}: {lines[j]}" for j in range(start, end)),
                        2500,
                    ),
                }
            )

            if len(hits) >= 5:
                return hits

    except Exception:
        return hits

    return hits


def probe_local_search(state: OCFixState) -> Dict[str, Any]:
    terms = build_search_terms(state)

    if not terms:
        return {"name": "local_search", "error": "no search terms extracted"}

    roots: List[Path] = []
    roots.extend(openclaw_state_dirs(state))

    oc = npm_openclaw_dir(state)
    if oc:
        roots.extend([oc / "dist", oc])
    roots = filter_allowed_scan_roots(roots, state)

    exts = {
        ".log",
        ".jsonl",
        ".js",
        ".mjs",
        ".cjs",
        ".json",
        ".yaml",
        ".yml",
        ".md",
        ".ts",
        ".txt",
    }

    hits: List[Dict[str, Any]] = []
    scanned = 0

    for root in roots:
        if not root.exists():
            continue

        for p in root.rglob("*"):
            if len(hits) >= 120 or scanned >= 3000:
                break

            if p.is_file() and (p.suffix in exts or p.name == "package.json"):
                scanned += 1
                hits.extend(search_file(p, terms))

        if len(hits) >= 120 or scanned >= 3000:
            break

    return {
        "name": "local_search",
        "terms": terms,
        "searched_roots": [str(p) for p in roots],
        "scanned_files": scanned,
        "hits": hits[:120],
    }


def run_process_listing() -> tuple[Dict[str, Any], str]:
    argv = ["ps", "-eo", "pid,ppid,user,lstart,cmd"]

    try:
        p = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=10,
        )
        stdout = p.stdout or ""
        return {
            "cmd": argv,
            "cwd": None,
            "returncode": p.returncode,
            "stdout": cap(stdout, 2000),
            "stderr": cap(p.stderr or ""),
        }, stdout
    except FileNotFoundError:
        return {
            "cmd": argv,
            "cwd": None,
            "error": "command not found",
        }, ""
    except subprocess.TimeoutExpired as e:
        stdout = e.stdout or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode(errors="replace")
        stderr = e.stderr or ""
        if isinstance(stderr, bytes):
            stderr = stderr.decode(errors="replace")
        return {
            "cmd": argv,
            "cwd": None,
            "error": "timeout after 10s",
            "stdout": cap(stdout, 2000),
            "stderr": cap(stderr),
        }, stdout


def probe_processes(state: OCFixState) -> Dict[str, Any]:
    result, stdout = run_process_listing()
    interesting = []

    for line in stdout.splitlines():
        low = line.lower()
        if "openclaw" in low or "node" in low or "ollama" in low:
            if "grep" not in low:
                interesting.append(line)

    pids = []
    for line in interesting:
        m = re.match(r"\s*(\d+)\s+", line)
        if m:
            pids.append(m.group(1))

    envs = [safe_read_process_environ(pid) for pid in pids[:12]]

    return {
        "name": "processes",
        "process_listing": result,
        "interesting_processes": interesting[:80],
        "env_subsets": envs,
    }


def probe_node_module_resolution(state: OCFixState) -> Dict[str, Any]:
    pkg = infer_npm_package(state)

    if not pkg:
        return {
            "name": "node_module_resolution",
            "error": "no npm package name inferred from problem/signature/observations",
        }

    oc = npm_openclaw_dir(state)

    results = [
        (
            {
                "cmd": ["npm", "ls", "-g", pkg],
                "skipped": "using configured npm_root fixture/path",
            }
            if npm_root_dir(state)
            else run_cmd(["npm", "ls", "-g", pkg], timeout=20)
        ),
    ]

    physical_path = None
    root = npm_root_dir(state)

    if root:
        physical_path = root / pkg
        results.append(run_cmd(["ls", "-la", str(physical_path)], timeout=8))
    else:
        npm_root = run_cmd(["npm", "root", "-g"], timeout=8)
        root_lines = (npm_root.get("stdout") or "").strip().splitlines()
        if root_lines:
            physical_path = Path(root_lines[0]) / pkg
            results.append(run_cmd(["ls", "-la", str(physical_path)], timeout=8))

    import_check_global = run_cmd(
        [
            "node",
            "-e",
            f"import('{pkg}').then(()=>console.log('GLOBAL_IMPORT_OK')).catch(e=>{{console.error(e); process.exit(1)}})",
        ],
        timeout=20,
        cwd=root,
    )
    results.append(import_check_global)

    if oc:
        import_check_from_openclaw = run_cmd(
            [
                "node",
                "-e",
                f"import('{pkg}').then(()=>console.log('OPENCLAW_CONTEXT_IMPORT_OK')).catch(e=>{{console.error(e); process.exit(1)}})",
            ],
            timeout=20,
            cwd=oc,
        )
    else:
        import_check_from_openclaw = {
            "error": "openclaw global package dir not found",
        }

    return {
        "name": "node_module_resolution",
        "package": pkg,
        "openclaw_dir": str(oc) if oc else None,
        "physical_path": str(physical_path) if physical_path else None,
        "results": results,
        "import_from_openclaw_dir": import_check_from_openclaw,
    }


def probe_package_dependency_check(state: OCFixState) -> Dict[str, Any]:
    pkg = infer_npm_package(state)
    oc = npm_openclaw_dir(state)

    if not oc:
        return {
            "name": "package_dependency_check",
            "error": "openclaw global package dir not found",
        }

    package_json = oc / "package.json"

    if not package_json.exists():
        return {
            "name": "package_dependency_check",
            "error": "openclaw package.json missing",
            "openclaw_dir": str(oc),
        }

    try:
        data = json.loads(package_json.read_text(errors="replace"))
    except Exception as e:
        return {
            "name": "package_dependency_check",
            "error": f"could not parse package.json: {e}",
            "openclaw_dir": str(oc),
        }

    sections = [
        "dependencies",
        "optionalDependencies",
        "peerDependencies",
        "devDependencies",
        "bundledDependencies",
        "bundleDependencies",
    ]

    found = {}

    for section in sections:
        value = data.get(section)

        if isinstance(value, dict):
            if pkg and pkg in value:
                found[section] = value[pkg]
            elif pkg:
                similar = {k: v for k, v in value.items() if pkg.lower() in k.lower() or k.lower() in pkg.lower()}
                if similar:
                    found[f"{section}_similar"] = similar

        elif isinstance(value, list) and pkg:
            matches = [x for x in value if str(x) == pkg]
            if matches:
                found[section] = matches

    grep_result = None
    if pkg:
        grep_result = run_cmd(
            ["grep", "-A5", "-B5", pkg, str(package_json)],
            timeout=8,
        )

    return {
        "name": "package_dependency_check",
        "package": pkg,
        "openclaw_dir": str(oc),
        "package_name": data.get("name"),
        "package_version": data.get("version"),
        "found_dependency_entries": found,
        "grep": grep_result,
    }
