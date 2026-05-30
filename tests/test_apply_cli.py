import json

import actions as actions_module
from cli import app
from typer.testing import CliRunner


def test_apply_cli_blocks_risky_plan_without_matching_approval(monkeypatch, tmp_path):
    monkeypatch.setattr(actions_module, "ACTIONS_DIR", tmp_path / "actions")
    plan_path = tmp_path / "risky.fix-plan.json"
    plan_path.write_text(
        json.dumps(
            {
                "schema_version": "ocfix.fix_plan.v1",
                "risk_level": "medium",
                "requires_approval": True,
                "source_rules": ["npm-missing-global-dependency"],
                "steps": [
                    {
                        "id": "install-package",
                        "risk_level": "medium",
                        "requires_approval": True,
                        "commands": [["npm", "install", "-g", "matrix-js-sdk"]],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    result = CliRunner().invoke(app, ["apply", str(plan_path)])

    assert result.exit_code == 2
    assert '"status": "blocked"' in result.output
    audit_files = list((tmp_path / "actions").glob("*-actions.jsonl"))
    assert len(audit_files) == 1
    assert '"kind": "apply_plan"' in audit_files[0].read_text(encoding="utf-8")
