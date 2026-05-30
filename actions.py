from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from config import ACTIONS_DIR
from ocfix_types import ActionRisk, CommandAction, FixPlan, FixPlanStep

RISK_ORDER: dict[ActionRisk, int] = {
    "low": 0,
    "medium": 1,
    "high": 2,
}

READ_ONLY_COMMANDS = {
    "which",
    "ps",
    "journalctl",
    "systemctl",
    "npm",
    "node",
    "ollama",
    "curl",
}

MUTATING_COMMANDS = {
    "apt",
    "apt-get",
    "brew",
    "chmod",
    "chown",
    "cp",
    "docker",
    "docker-compose",
    "install",
    "ln",
    "mkdir",
    "mv",
    "npm",
    "pnpm",
    "rm",
    "rmdir",
    "systemctl",
    "touch",
    "yarn",
}

SHELL_METACHAR_RE = re.compile(r"[;&|<>`$()]")


def normalize_action_risk(value: Any) -> ActionRisk:
    raw = str(value or "medium").strip().lower()
    if raw in {"critical", "high"}:
        return "high"
    if raw == "low":
        return "low"
    return "medium"


def max_action_risk(risks: list[ActionRisk]) -> ActionRisk:
    if not risks:
        return "medium"
    return max(risks, key=lambda risk: RISK_ORDER[risk])


def command_basename(argv: list[str]) -> str:
    if not argv:
        return ""
    return Path(str(argv[0])).name


def has_shell_metacharacters(argv: list[str]) -> bool:
    return any(SHELL_METACHAR_RE.search(str(part)) for part in argv)


def classify_command(argv: list[str]) -> tuple[ActionRisk, bool, str]:
    if not argv:
        return "high", True, "empty command is not executable"

    command = command_basename(argv)
    args = [str(arg) for arg in argv[1:]]

    if has_shell_metacharacters([str(part) for part in argv]):
        return "high", True, "shell metacharacters are blocked by policy"

    if command in {"rm", "mv", "chmod", "chown", "apt", "apt-get"}:
        return "high", True, f"{command} can mutate the host"

    if command == "systemctl":
        if args[:1] == ["status"] or args[:1] == ["is-active"]:
            return "low", False, "systemctl read-only status check"
        return "high", True, "systemctl operation can mutate service state"

    if command == "journalctl":
        if any(arg.startswith("-n") for arg in args) or "-n" in args:
            return "low", False, "journalctl bounded read-only log check"
        return "medium", True, "journalctl without a bounded tail can expose too much data"

    if command == "npm":
        if args[:1] in (["ls"], ["root"], ["view"]):
            return "low", False, "npm read-only metadata check"
        return "medium", True, "npm operation can change package state"

    if command == "ollama":
        if args[:1] == ["list"]:
            return "low", False, "ollama model list is read-only"
        return "medium", True, "ollama operation may pull, run, or change model state"

    if command == "curl":
        if any(arg in {"-X", "--request"} for arg in args):
            return "medium", True, "curl with explicit method requires approval"
        return "low", False, "curl default GET check"

    if command in {"which", "ps", "node"}:
        return "low", False, f"{command} is allowed as a read-only check"

    if command in MUTATING_COMMANDS:
        return "high", True, f"{command} is treated as mutating by policy"

    if command in READ_ONLY_COMMANDS:
        return "medium", True, f"{command} requires explicit policy review"

    return "medium", True, "unknown command requires explicit approval"


def fix_plan_id(plan: FixPlan) -> str:
    payload = {
        "schema_version": plan.get("schema_version"),
        "source_rules": plan.get("source_rules", []),
        "steps": [
            {
                "id": step.get("id"),
                "risk_level": step.get("risk_level"),
                "commands": step.get("commands", []),
            }
            for step in plan.get("steps", [])
            if isinstance(step, dict)
        ],
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    return f"plan-{digest[:12]}"


def command_actions_from_fix_plan(plan: FixPlan) -> list[CommandAction]:
    actions: list[CommandAction] = []
    for step_index, step in enumerate(plan.get("steps", []), start=1):
        if not isinstance(step, dict):
            continue
        actions.extend(command_actions_from_step(step, step_index))
    return actions


def command_actions_from_step(step: FixPlanStep, step_index: int) -> list[CommandAction]:
    actions: list[CommandAction] = []
    for command_index, command in enumerate(step.get("commands", []) or [], start=1):
        if not isinstance(command, list):
            continue
        argv = [str(part) for part in command]
        command_risk, command_requires_approval, reason = classify_command(argv)
        step_risk = normalize_action_risk(step.get("risk_level"))
        risk = max_action_risk([command_risk, step_risk])
        requires_approval = command_requires_approval or bool(step.get("requires_approval")) or risk != "low"
        actions.append(
            {
                "id": f"{step.get('id') or f'step-{step_index}'}-cmd-{command_index}",
                "kind": "command",
                "title": str(step.get("title") or "Command action"),
                "summary": str(step.get("summary") or ""),
                "argv": argv,
                "risk_level": risk,
                "requires_approval": requires_approval,
                "approval_reason": reason,
                "status": "proposed",
                "source_step_id": str(step.get("id") or f"step-{step_index}"),
                "evidence": [str(item) for item in step.get("evidence", []) if item],
                "rollback": "Nicht automatisch definiert; vor Ausfuehrung manuell festlegen.",
                "verification": [],
            }
        )
    return actions


def load_fix_plan(path: Path) -> FixPlan:
    if not path.is_file():
        raise FileNotFoundError(f"Fix plan not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Fix plan must be a JSON object: {path}")
    return data


def evaluate_plan_application(plan: FixPlan, approve: str | None = None) -> dict[str, Any]:
    plan_id = fix_plan_id(plan)
    actions = command_actions_from_fix_plan(plan)
    plan_requires_approval = bool(plan.get("requires_approval")) or any(
        bool(action.get("requires_approval")) for action in actions
    )
    approved = bool(approve and approve == plan_id)
    blocked = plan_requires_approval and not approved
    status = "blocked" if blocked else "dry_run"

    evaluated_actions = []
    for action in actions:
        action_status = "blocked" if blocked and action.get("requires_approval") else "dry_run"
        evaluated_actions.append({**action, "status": action_status})

    return {
        "schema_version": "ocfix.action_evaluation.v1",
        "plan_id": plan_id,
        "status": status,
        "approved": approved,
        "approval_required": plan_requires_approval,
        "approval_hint": None if approved else f"rerun with --approve {plan_id}",
        "execution_enabled": False,
        "execution_note": "This skeleton validates and audits actions but does not execute commands.",
        "plan_risk_level": plan.get("risk_level", "medium"),
        "actions": evaluated_actions,
    }


def audit_path(now: dt.datetime | None = None) -> Path:
    ACTIONS_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = (now or dt.datetime.now()).strftime("%Y%m%d")
    return ACTIONS_DIR / f"{timestamp}-actions.jsonl"


def write_audit_event(event: dict[str, Any]) -> Path:
    path = audit_path()
    payload = {
        "ts": dt.datetime.now().isoformat(timespec="seconds"),
        **event,
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, default=str) + "\n")
    return path


def read_audit_events(limit: int = 20) -> list[dict[str, Any]]:
    ACTIONS_DIR.mkdir(parents=True, exist_ok=True)
    events: list[dict[str, Any]] = []
    for path in sorted(ACTIONS_DIR.glob("*-actions.jsonl"), reverse=True):
        for line in reversed(path.read_text(encoding="utf-8", errors="replace").splitlines()):
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                event = {"_parse_error": line}
            event["_path"] = str(path)
            events.append(event)
            if len(events) >= limit:
                return events
    return events
