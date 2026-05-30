import json

import probes.ollama as ollama_module
from fakes import FakeWebResponse, fake_urlopen_factory
from probes.ollama import probe_ollama_model_check, probe_ollama_tags


def test_probe_ollama_tags_reads_local_api_with_fake_response(monkeypatch):
    monkeypatch.setattr(ollama_module, "OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    fake_urlopen = fake_urlopen_factory(
        FakeWebResponse(json.dumps({"models": [{"name": "llama3.2:latest"}, {"name": "qwen3-embedding:4b"}]}))
    )
    monkeypatch.setattr(ollama_module.urllib.request, "urlopen", fake_urlopen)

    result = probe_ollama_tags({})

    assert result["ok"] is True
    assert result["model_names"] == ["llama3.2:latest", "qwen3-embedding:4b"]
    assert fake_urlopen.calls[0]["url"] == "http://127.0.0.1:11434/api/tags"


def test_probe_ollama_model_check_reports_missing_model(monkeypatch):
    monkeypatch.setattr(
        ollama_module,
        "probe_ollama_tags",
        lambda state: {"ok": True, "model_names": ["llama3.2:latest"]},
    )

    result = probe_ollama_model_check({"ollama_model": "missing-model:latest"})

    assert result["expected_model"] == "missing-model:latest"
    assert result["installed"] is False
    assert result["hint"] == "Pruefe: ollama pull missing-model:latest"
