from adaptive_probes import adaptive_probe_candidates
from findings import add_finding
from ocfix_probes import probe_descriptions
from probes.registry import PROBES


def test_adaptive_probe_candidates_prefers_config_probe_for_unchecked_config_key():
    state = {"facts": {}, "observations": []}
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

    candidates = adaptive_probe_candidates(
        state,
        PROBES,
        available_probe_names=["configs", "openclaw_media_image_config", "versions"],
    )

    assert candidates[:2] == ["openclaw_media_image_config", "configs"]


def test_adaptive_probe_candidates_prefers_version_probe_for_version_signal():
    state = {"facts": {}, "observations": []}
    state = add_finding(
        state,
        {
            "source_type": "web",
            "source_name": "openclaw_registry_versions",
            "claim_type": "version_signal",
            "claim": "A newer OpenClaw version may contain the fix.",
            "local_validation": "not_checked",
        },
    )

    candidates = adaptive_probe_candidates(
        state,
        PROBES,
        available_probe_names=["versions", "configs"],
    )

    assert candidates == ["versions"]


def test_adaptive_probe_candidates_prefers_ollama_model_probe_for_model_claim():
    state = {"facts": {}, "observations": []}
    state = add_finding(
        state,
        {
            "source_type": "web",
            "source_name": "openclaw_docs_pages",
            "claim_type": "known_issue",
            "claim": "The configured Ollama vision model may be missing locally.",
            "local_validation": "not_checked",
        },
    )

    candidates = adaptive_probe_candidates(
        state,
        PROBES,
        available_probe_names=["ollama_model_check", "ollama_tags", "local_search"],
    )

    assert "ollama_model_check" in candidates
    assert candidates.index("ollama_model_check") < candidates.index("ollama_tags")


def test_probe_descriptions_include_adaptive_metadata():
    descriptions = probe_descriptions(PROBES)

    assert "config_key" in descriptions["openclaw_media_image_config"]["validates_claim_types"]
    assert "openclaw" in descriptions["openclaw_media_image_config"]["components"]
    assert descriptions["configs"]["privacy_level"] == "medium"
