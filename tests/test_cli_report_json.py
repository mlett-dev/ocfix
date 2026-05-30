import json
from pathlib import Path

from cli import load_report_json_for, markdown_report_path_for, report_json_path_for


def test_report_json_path_for_markdown_report():
    path = report_json_path_for(Path("reports/example.md"))

    assert str(path) == "reports/example.report.json"


def test_markdown_report_path_for_json_report(tmp_path):
    path = tmp_path / "example.report.json"

    assert markdown_report_path_for(path) == tmp_path / "example.md"


def test_load_report_json_for_sibling_markdown_report(tmp_path):
    markdown = tmp_path / "example.md"
    markdown.write_text("# Example\n", encoding="utf-8")
    report_json = tmp_path / "example.report.json"
    report_json.write_text(json.dumps({"schema_version": "ocfix.report.v1"}), encoding="utf-8")

    loaded = load_report_json_for(markdown)

    assert loaded["available"] is True
    assert loaded["path"] == str(report_json)
    assert loaded["data"]["schema_version"] == "ocfix.report.v1"


def test_load_report_json_for_missing_sibling(tmp_path):
    markdown = tmp_path / "example.md"
    markdown.write_text("# Example\n", encoding="utf-8")

    loaded = load_report_json_for(markdown)

    assert loaded["available"] is False
    assert loaded["path"] == str(tmp_path / "example.report.json")
