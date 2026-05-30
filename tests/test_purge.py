import json

import cli as cli_module
from cli import app, purge_targets
from typer.testing import CliRunner


def patch_purge_paths(monkeypatch, tmp_path):
    monkeypatch.setattr(cli_module, "REPORT_DIR", tmp_path / "reports")
    monkeypatch.setattr(cli_module, "TRACE_DIR", tmp_path / "traces")
    monkeypatch.setattr(cli_module, "WEB_CACHE_DIR", tmp_path / "web-cache")
    monkeypatch.setattr(cli_module, "RAG_DB_PATH", tmp_path / "state/rag.sqlite")
    monkeypatch.setattr(cli_module, "RAG_FAISS_DIR", tmp_path / "state/rag-faiss")


def create_purge_artifacts(tmp_path):
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports/example.md").write_text("# report\n", encoding="utf-8")
    (tmp_path / "traces").mkdir()
    (tmp_path / "traces/example.jsonl").write_text("{}\n", encoding="utf-8")
    (tmp_path / "web-cache").mkdir()
    (tmp_path / "web-cache/example.json").write_text("{}\n", encoding="utf-8")
    (tmp_path / "state").mkdir()
    (tmp_path / "state/rag.sqlite").write_text("sqlite", encoding="utf-8")
    (tmp_path / "state/rag-faiss").mkdir()
    (tmp_path / "state/rag-faiss/index.faiss").write_text("faiss", encoding="utf-8")


def test_purge_targets_rejects_unknown_sources(tmp_path, monkeypatch):
    patch_purge_paths(monkeypatch, tmp_path)

    result = CliRunner().invoke(app, ["purge", "--sources", "reports,unknown", "--json"])

    assert result.exit_code != 0
    assert "Unbekannte purge source" in result.output


def test_purge_dry_run_reports_targets_without_deleting(monkeypatch, tmp_path):
    patch_purge_paths(monkeypatch, tmp_path)
    create_purge_artifacts(tmp_path)

    result = CliRunner().invoke(app, ["purge", "--sources", "reports,rag", "--json"])
    payload = json.loads(result.output)

    assert result.exit_code == 0
    assert payload["dry_run"] is True
    assert len(payload["targets"]) == 3
    assert all(item["deleted"] is False for item in payload["targets"])
    assert (tmp_path / "reports/example.md").is_file()
    assert (tmp_path / "state/rag.sqlite").is_file()


def test_purge_confirm_deletes_selected_artifacts(monkeypatch, tmp_path):
    patch_purge_paths(monkeypatch, tmp_path)
    create_purge_artifacts(tmp_path)

    result = CliRunner().invoke(app, ["purge", "--sources", "web-cache,rag", "--confirm", "--json"])
    payload = json.loads(result.output)

    assert result.exit_code == 0
    assert payload["dry_run"] is False
    assert any(item["deleted"] is True for item in payload["targets"])
    assert not (tmp_path / "web-cache").exists()
    assert not (tmp_path / "state/rag.sqlite").exists()
    assert not (tmp_path / "state/rag-faiss").exists()
    assert (tmp_path / "reports/example.md").is_file()


def test_purge_targets_describes_missing_paths(monkeypatch, tmp_path):
    patch_purge_paths(monkeypatch, tmp_path)

    targets = purge_targets("reports")

    assert targets == [
        {
            "source": "reports",
            "path": str(tmp_path / "reports"),
            "exists": False,
            "kind": "missing",
        }
    ]
