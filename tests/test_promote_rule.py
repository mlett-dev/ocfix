import json

import cli as cli_module
from cli import app, build_rule_promotion
from typer.testing import CliRunner


def candidate_yaml(rule_id: str = "candidate-rule") -> str:
    return f"""
id: {rule_id}
title: Candidate rule
category: test
priority: high
risk: medium
triggers:
  any:
    - "specific failure"
  context:
    - ocfix-test
probes:
  - rules
recommended_fix:
  type: manual-review
  summary: Review evidence before changing anything.
false_positive_risks:
  - "May match copied fixture logs."
tests:
  positive:
    - name: matches
      text: "ocfix-test specific failure"
  negative:
    - name: misses-without-context
      text: "specific failure"
"""


def patch_rule_dirs(monkeypatch, tmp_path):
    monkeypatch.setattr(cli_module, "RULE_CANDIDATES_DIR", tmp_path / "rule-candidates")
    monkeypatch.setattr(cli_module, "RULES_DIR", tmp_path / "rules")


def test_build_rule_promotion_validates_candidate(monkeypatch, tmp_path):
    patch_rule_dirs(monkeypatch, tmp_path)
    candidate_dir = tmp_path / "rule-candidates"
    candidate_dir.mkdir()
    candidate_path = candidate_dir / "candidate-rule.candidate.yaml"
    candidate_path.write_text(candidate_yaml(), encoding="utf-8")

    promotion = build_rule_promotion(candidate_path)

    assert promotion["ok"] is True
    assert promotion["rule_id"] == "candidate-rule"
    assert promotion["test_result"]["ok"] is True


def test_promote_rule_dry_run_does_not_write_active_rule(monkeypatch, tmp_path):
    patch_rule_dirs(monkeypatch, tmp_path)
    candidate_dir = tmp_path / "rule-candidates"
    candidate_dir.mkdir()
    (candidate_dir / "candidate-rule.candidate.yaml").write_text(candidate_yaml(), encoding="utf-8")

    result = CliRunner().invoke(app, ["promote-rule", "candidate-rule", "--json"])
    payload = json.loads(result.output)

    assert result.exit_code == 0
    assert payload["dry_run"] is True
    assert payload["promoted"] is False
    assert not (tmp_path / "rules/candidate-rule.yaml").exists()


def test_promote_rule_confirm_writes_active_rule(monkeypatch, tmp_path):
    patch_rule_dirs(monkeypatch, tmp_path)
    candidate_dir = tmp_path / "rule-candidates"
    candidate_dir.mkdir()
    (candidate_dir / "candidate-rule.candidate.yaml").write_text(candidate_yaml(), encoding="utf-8")

    result = CliRunner().invoke(app, ["promote-rule", "candidate-rule", "--confirm", "--json"])
    payload = json.loads(result.output)

    assert result.exit_code == 0
    assert payload["promoted"] is True
    assert payload["active_validation_ok"] is True
    assert (tmp_path / "rules/candidate-rule.yaml").is_file()


def test_promote_rule_blocks_invalid_candidate(monkeypatch, tmp_path):
    patch_rule_dirs(monkeypatch, tmp_path)
    candidate_dir = tmp_path / "rule-candidates"
    candidate_dir.mkdir()
    (candidate_dir / "bad.candidate.yaml").write_text(candidate_yaml("bad").replace("false_positive_risks:", "x:"), encoding="utf-8")

    result = CliRunner().invoke(app, ["promote-rule", "bad", "--json"])
    payload = json.loads(result.output)

    assert result.exit_code == 1
    assert payload["ok"] is False
    assert any("false_positive_risks" in error for error in payload["errors"])
