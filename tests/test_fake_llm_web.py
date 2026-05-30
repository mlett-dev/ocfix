import json

import cli as cli_module
import web_cache as web_cache_module
from cli import app
from fakes import FakeLLM, FakeWebResponse, fake_urlopen_factory
from typer.testing import CliRunner


def test_propose_rule_uses_fake_llm_and_validates_candidate(monkeypatch, tmp_path):
    report = tmp_path / "demo.md"
    report.write_text("# Demo\nOpenClaw cannot find package 'matrix-js-sdk'\n", encoding="utf-8")
    report_json = tmp_path / "demo.report.json"
    report_json.write_text(
        json.dumps({"schema_version": "ocfix.report.v1", "diagnosis": {"root_cause": "missing dependency"}}),
        encoding="utf-8",
    )
    fake_llm = FakeLLM(
        """
id: matrix-js-sdk-candidate
title: Matrix JS SDK missing
category: npm-resolution
priority: high
triggers:
  any:
    - "Cannot find package 'matrix-js-sdk'"
  context:
    - openclaw
probes:
  - npm_package
recommended_fix:
  type: manual-review
  summary: Review OpenClaw package dependencies before changing anything.
risk: medium
false_positive_risks:
  - "Could match copied OpenClaw logs in unrelated troubleshooting notes."
tests:
  positive:
    - name: openclaw-missing
      text: "OpenClaw failed: Cannot find package 'matrix-js-sdk'"
  negative:
    - name: generic-node
      text: "Node failed: Cannot find package 'matrix-js-sdk'"
notes:
  - "Uses structured report context and Markdown evidence."
"""
    )
    monkeypatch.setattr(cli_module, "RULE_CANDIDATES_DIR", tmp_path / "rule_candidates")
    monkeypatch.setattr(cli_module, "make_llm", lambda: fake_llm)
    monkeypatch.setattr(cli_module, "trace_event", lambda *_args, **_kwargs: None)

    result = CliRunner().invoke(app, ["propose-rule", str(report)])

    candidate_path = tmp_path / "rule_candidates/matrix-js-sdk-candidate.candidate.yaml"
    assert result.exit_code == 0
    assert candidate_path.is_file()
    assert "Strukturierter JSON-Report-Kontext" in fake_llm.requests[0][1].content
    assert "false_positive_risks" in candidate_path.read_text(encoding="utf-8")


def test_web_get_json_uses_fake_urlopen_and_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(web_cache_module, "WEB_CACHE_DIR", tmp_path / "web-cache")
    fake_urlopen = fake_urlopen_factory(FakeWebResponse('{"tag_name":"v1.2.3"}'))
    monkeypatch.setattr(web_cache_module.urllib.request, "urlopen", fake_urlopen)
    url = "https://api.github.com/repos/example/openclaw/releases/latest"

    first = web_cache_module.web_get_json(url)
    second = web_cache_module.web_get_json(url)

    assert first["ok"] is True
    assert first["data"]["tag_name"] == "v1.2.3"
    assert second["cache_hit"] is True
    assert len(fake_urlopen.calls) == 1


def test_web_get_json_offline_mode_does_not_fetch(monkeypatch, tmp_path):
    monkeypatch.setattr(web_cache_module, "WEB_CACHE_DIR", tmp_path / "web-cache")
    fake_urlopen = fake_urlopen_factory(FakeWebResponse('{"tag_name":"v1.2.3"}'))
    monkeypatch.setattr(web_cache_module.urllib.request, "urlopen", fake_urlopen)

    result = web_cache_module.web_get_json(
        "https://api.github.com/repos/example/openclaw/releases/latest",
        mode="offline",
    )

    assert result["ok"] is False
    assert result["web_mode"] == "offline"
    assert "offline" in result["error"]
    assert fake_urlopen.calls == []


def test_web_get_json_cached_only_returns_stale_cache_without_fetch(monkeypatch, tmp_path):
    monkeypatch.setattr(web_cache_module, "WEB_CACHE_DIR", tmp_path / "web-cache")
    url = "https://api.github.com/repos/example/openclaw/releases/latest"
    cache_path = web_cache_module.web_cache_path("GET", url)
    cache_path.write_text(
        json.dumps({"ok": True, "url": url, "fetched_at_epoch": 1, "data": {"tag_name": "cached"}}),
        encoding="utf-8",
    )
    fake_urlopen = fake_urlopen_factory(FakeWebResponse('{"tag_name":"live"}'))
    monkeypatch.setattr(web_cache_module.urllib.request, "urlopen", fake_urlopen)

    result = web_cache_module.web_get_json(url, ttl_seconds=1, mode="cached-only")

    assert result["ok"] is True
    assert result["cache_hit"] is True
    assert result["cache_stale"] is True
    assert result["data"]["tag_name"] == "cached"
    assert fake_urlopen.calls == []
