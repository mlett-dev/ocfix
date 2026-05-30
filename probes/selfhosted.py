from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable

from common import configured_scan_roots, read_text, run_cmd, tail_text


def find_named_files(state: dict[str, Any], names: Iterable[str], *, limit: int = 12) -> list[Path]:
    roots = [root for root in configured_scan_roots(state) if root.is_dir()]
    wanted = set(names)
    found: list[Path] = []
    scanned = 0
    for root in roots:
        for path in root.rglob("*"):
            scanned += 1
            if scanned > 3000 or len(found) >= limit:
                return found
            if path.is_file() and path.name in wanted and path not in found:
                found.append(path)
    return found


def file_payload(paths: list[Path], *, tail: bool = False) -> list[dict[str, str]]:
    return [
        {
            "path": str(path),
            "content": tail_text(path, 160) if tail else read_text(path, 30000),
        }
        for path in paths
    ]


def probe_nextcloud_occ_status(state: dict[str, Any]) -> Dict[str, Any]:
    root = Path(str(state.get("nextcloud_root", ""))).expanduser() if state.get("nextcloud_root") else None
    occ_path = root / "occ" if root else Path("occ")
    return {
        "name": "nextcloud_occ_status",
        "nextcloud_root": str(root) if root else None,
        "results": [
            run_cmd(["which", "php"], timeout=8),
            run_cmd(["php", str(occ_path), "status"], timeout=20, cwd=root if root and root.is_dir() else None),
        ],
    }


def probe_nextcloud_config(state: dict[str, Any]) -> Dict[str, Any]:
    paths = find_named_files(state, ["config.php"])
    return {
        "name": "nextcloud_config",
        "scan_roots": [str(path) for path in configured_scan_roots(state)],
        "files": file_payload(paths),
        "skipped": None if paths else "no config.php found under configured scan_roots",
    }


def probe_nextcloud_logs(state: dict[str, Any]) -> Dict[str, Any]:
    paths = find_named_files(state, ["nextcloud.log"])
    return {
        "name": "nextcloud_logs",
        "scan_roots": [str(path) for path in configured_scan_roots(state)],
        "files": file_payload(paths, tail=True),
        "skipped": None if paths else "no nextcloud.log found under configured scan_roots",
    }


def probe_matrix_service_status(state: dict[str, Any]) -> Dict[str, Any]:
    services = ["matrix-synapse.service", "synapse.service", "conduit.service", "dendrite.service"]
    return {
        "name": "matrix_service_status",
        "results": [run_cmd(["systemctl", "status", service, "--no-pager"], timeout=8) for service in services],
    }


def probe_matrix_config(state: dict[str, Any]) -> Dict[str, Any]:
    paths = find_named_files(state, ["homeserver.yaml", "homeserver.yml", "conduit.toml", "dendrite.yaml"])
    return {
        "name": "matrix_config",
        "scan_roots": [str(path) for path in configured_scan_roots(state)],
        "files": file_payload(paths),
        "skipped": None if paths else "no Matrix config found under configured scan_roots",
    }


def probe_matrix_logs(state: dict[str, Any]) -> Dict[str, Any]:
    paths = find_named_files(state, ["homeserver.log", "synapse.log", "conduit.log", "dendrite.log"])
    return {
        "name": "matrix_logs",
        "scan_roots": [str(path) for path in configured_scan_roots(state)],
        "files": file_payload(paths, tail=True),
        "skipped": None if paths else "no Matrix log found under configured scan_roots",
    }


def probe_anytype_processes(state: dict[str, Any]) -> Dict[str, Any]:
    result = run_cmd(["ps", "-eo", "pid,ppid,user,lstart,cmd"], timeout=10)
    lines = [
        line
        for line in str(result.get("stdout") or "").splitlines()
        if "anytype" in line.lower() or "any-sync" in line.lower()
    ][:80]
    return {
        "name": "anytype_processes",
        "process_listing": result,
        "interesting_processes": lines,
    }


def probe_anytype_configs(state: dict[str, Any]) -> Dict[str, Any]:
    paths = find_named_files(state, ["docker-compose.yml", "docker-compose.yaml", ".env", "config.yml", "config.yaml"])
    return {
        "name": "anytype_configs",
        "scan_roots": [str(path) for path in configured_scan_roots(state)],
        "files": file_payload(paths),
        "skipped": None if paths else "no Anytype config candidates found under configured scan_roots",
    }


def probe_anytype_logs(state: dict[str, Any]) -> Dict[str, Any]:
    paths = find_named_files(state, ["anytype.log", "any-sync.log", "node.log"])
    return {
        "name": "anytype_logs",
        "scan_roots": [str(path) for path in configured_scan_roots(state)],
        "files": file_payload(paths, tail=True),
        "skipped": None if paths else "no Anytype log candidates found under configured scan_roots",
    }
