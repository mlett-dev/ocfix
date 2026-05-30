import graph as graph_module
from findings import add_finding
from graph import investigate_node


def test_investigate_node_filters_available_probes_by_target(monkeypatch):
    captured = {}

    def fake_llm_json(system, user, *, label, thread_id, **kwargs):
        captured["user"] = user
        return {
            "hypotheses": [],
            "probes_to_run": ["ollama_tags", "openclaw_github_releases"],
            "need_more_evidence": True,
            "reason": "test",
        }

    monkeypatch.setattr(graph_module, "llm_json", fake_llm_json)
    state = {
        "target": "ollama",
        "thread_id": "target-test",
        "user_problem": "Ollama model missing",
        "facts": {},
        "observations": [],
        "ran_probes": [],
        "round": 0,
        "max_rounds": 1,
    }

    result = investigate_node(state)

    assert result["proposed_probes"] == ["ollama_tags"]
    assert "ollama_model_check" in captured["user"]
    assert "openclaw_github_releases" not in captured["user"]


def test_investigate_node_uses_unchecked_findings_for_probe_selection(monkeypatch):
    def fake_llm_json(system, user, *, label, thread_id, **kwargs):
        return {
            "hypotheses": [],
            "probes_to_run": [],
            "need_more_evidence": True,
            "reason": "test",
        }

    monkeypatch.setattr(graph_module, "llm_json", fake_llm_json)
    state = {
        "target": "openclaw",
        "thread_id": "finding-probe-test",
        "user_problem": "OpenClaw media image timeout",
        "facts": {},
        "observations": [],
        "ran_probes": ["versions", "recent_sessions"],
        "round": 0,
        "max_rounds": 1,
    }
    state = add_finding(
        state,
        {
            "source_type": "web",
            "source_name": "openclaw_docs_pages",
            "claim_type": "config_key",
            "claim": "Docs mention `tools.media.image.timeoutSeconds`.",
            "local_validation": "not_checked",
        },
    )

    result = investigate_node(state)

    assert result["proposed_probes"][:2] == ["openclaw_media_image_config", "configs"]
    assert result["need_more"] is True
