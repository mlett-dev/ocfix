import json

import status as status_module
from status import build_status_report, file_summary, safe_rag_stats


def test_file_summary_returns_metadata(tmp_path):
    path = tmp_path / "report.md"
    path.write_text("# report\n", encoding="utf-8")

    summary = file_summary(path)

    assert summary["path"] == str(path)
    assert summary["bytes"] == len("# report\n")
    assert "modified_at" in summary


def test_safe_rag_stats_handles_missing_db(monkeypatch, tmp_path):
    monkeypatch.setattr(status_module, "RAG_DB_PATH", tmp_path / "missing-rag.sqlite")

    stats = safe_rag_stats()

    assert stats["exists"] is False
    assert stats["documents"] == 0
    assert stats["chunks"] == 0


def test_build_status_report_collects_reports_rules_and_actions(monkeypatch, tmp_path):
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()
    (reports_dir / "example.md").write_text("# Example\n", encoding="utf-8")
    (reports_dir / "example.report.json").write_text(json.dumps({"schema_version": "ocfix.report.v1"}), encoding="utf-8")
    (reports_dir / "example.fix-plan.json").write_text(
        json.dumps({"schema_version": "ocfix.fix_plan.v1"}),
        encoding="utf-8",
    )
    monkeypatch.setattr(status_module, "REPORT_DIR", reports_dir)
    monkeypatch.setattr(status_module, "ACTIONS_DIR", tmp_path / "actions")
    monkeypatch.setattr(status_module, "RULES_DIR", tmp_path / "rules")
    monkeypatch.setattr(status_module, "RAG_DB_PATH", tmp_path / "missing-rag.sqlite")
    monkeypatch.setattr(
        status_module,
        "read_audit_events",
        lambda limit=20: [
            {"ts": "2026-05-07T00:00:00", "kind": "apply_plan", "evaluation": {"status": "blocked"}}
        ],
    )
    monkeypatch.setattr(status_module, "load_rules", lambda: [{"id": "example-rule"}])

    report = build_status_report(limit=3)

    assert report["schema_version"] == "ocfix.status.v1"
    assert len(report["recent_reports"]) == 1
    assert len(report["recent_report_json"]) == 1
    assert len(report["recent_fix_plans"]) == 1
    assert report["rules"]["active_count"] == 1
    assert report["recent_actions"][0]["evaluation"]["status"] == "blocked"
    assert report["rag"]["exists"] is False
