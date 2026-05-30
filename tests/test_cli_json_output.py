import json

import actions as actions_module
from cli import app
from typer.testing import CliRunner


def write_sample_fix_plan(path):
    path.write_text(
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


def test_plan_json_outputs_machine_readable_payload(tmp_path):
    plan_path = tmp_path / "sample.fix-plan.json"
    write_sample_fix_plan(plan_path)

    result = CliRunner().invoke(app, ["plan", str(plan_path), "--json"])
    payload = json.loads(result.output)

    assert result.exit_code == 0
    assert payload["fix_plan_path"] == str(plan_path)
    assert payload["plan_id"].startswith("plan-")
    assert payload["action_evaluation"]["status"] == "blocked"


def test_apply_json_outputs_machine_readable_blocked_payload(monkeypatch, tmp_path):
    monkeypatch.setattr(actions_module, "ACTIONS_DIR", tmp_path / "actions")
    plan_path = tmp_path / "sample.fix-plan.json"
    write_sample_fix_plan(plan_path)

    result = CliRunner().invoke(app, ["apply", str(plan_path), "--json"])
    payload = json.loads(result.output)

    assert result.exit_code == 2
    assert payload["audit_file"].endswith("-actions.jsonl")
    assert payload["action_evaluation"]["status"] == "blocked"


def test_list_probes_json_outputs_probe_catalog():
    result = CliRunner().invoke(app, ["list-probes", "--json"])
    payload = json.loads(result.output)

    assert result.exit_code == 0
    assert payload["target"] is None
    assert payload["probes"]["versions"]["kind"] == "local"
    assert payload["probes"]["rules"]["kind"] == "rule"


def test_list_probes_target_json_outputs_ollama_catalog():
    result = CliRunner().invoke(app, ["list-probes", "--target", "ollama", "--json"])
    payload = json.loads(result.output)

    assert result.exit_code == 0
    assert payload["target"] == "ollama"
    assert "ollama" in payload["available_targets"]
    assert "ollama_versions" in payload["probes"]
    assert "ollama_model_check" in payload["probes"]
    assert "openclaw_github_releases" not in payload["probes"]


def test_list_probes_default_output_uses_rich_table():
    result = CliRunner().invoke(app, ["list-probes"])

    assert result.exit_code == 0
    assert "OCFix Probe Catalog" in result.output
    assert "versions" in result.output
    assert "rules" in result.output


def test_list_probes_target_default_output_uses_target_title():
    result = CliRunner().invoke(app, ["list-probes", "--target", "ollama"])

    assert result.exit_code == 0
    assert "OCFix Probe Catalog: Ollama" in result.output
    assert "ollama_versions" in result.output


def test_targets_json_outputs_docs_providers():
    result = CliRunner().invoke(app, ["targets", "--json"])
    payload = json.loads(result.output)

    assert result.exit_code == 0
    assert payload["schema_version"] == "ocfix.targets.v1"
    assert "ollama/ollama" in payload["targets"]["ollama"]["docs_provider"]["github_repos"]
    assert payload["targets"]["nextcloud"]["probe_set"]["baseline"]
