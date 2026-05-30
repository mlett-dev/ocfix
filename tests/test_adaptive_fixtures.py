import json
from pathlib import Path

from cli import build_initial_state, load_fixture_context
from findings import add_finding, findings_by_type, findings_from_state
from finding_validation import validate_findings
from fix_plan import build_fix_plan
from probes.local import probe_configs, probe_openclaw_media_image_config, probe_recent_sessions
from synthesis import synthesize_findings


FIXTURE_ROOT = Path("examples/fixtures")


def fixture_state(name: str):
    context = load_fixture_context(FIXTURE_ROOT / name)
    return build_initial_state(
        context["problem"],
        max_rounds=0,
        thread_id=f"fixture-{name}",
        profiles="fixture",
        state_dirs=None,
        web=False,
        rag=False,
        rag_auto_index=False,
        fixture_context=context,
        use_env_defaults=False,
    )


def test_media_image_missing_config_fixture_produces_confirmed_fix_candidate(monkeypatch):
    monkeypatch.setenv("OCFIX_OPENCLAW_STATE_DIRS", "")
    state = fixture_state("openclaw-media-image-missing-config")
    state["observations"] = [
        probe_recent_sessions(state),
        probe_openclaw_media_image_config(state),
        probe_configs(state),
    ]
    state["ran_probes"] = ["recent_sessions", "openclaw_media_image_config", "configs"]
    state = add_finding(
        state,
        {
            "source_type": "web",
            "source_name": "fixture_docs",
            "claim_type": "config_key",
            "claim": "Fixture docs mention `tools.media.image.timeoutSeconds`.",
            "confidence": 0.7,
            "local_validation": "not_checked",
            "recommended_next_probe_names": ["openclaw_media_image_config"],
        },
    )

    state = synthesize_findings(validate_findings(state))
    plan = build_fix_plan(state)

    assert findings_from_state(state)[0]["local_validation"] == "contradicted"
    assert findings_by_type(state, "local_mismatch")
    assert state["facts"]["synthesis"]["fix_candidates"][0]["action_type"] == "config-review"
    assert plan["steps"][0]["source"] == "fix_candidate"
    assert plan["steps"][0]["action_type"] == "config-review"


def test_unknown_upstream_config_key_fixture_works_without_rule_match(monkeypatch):
    monkeypatch.setenv("OCFIX_OPENCLAW_STATE_DIRS", "")
    state = fixture_state("openclaw-new-upstream-config-key")
    state["observations"] = [probe_configs(state)]
    state["ran_probes"] = ["configs"]
    state = add_finding(
        state,
        {
            "source_type": "web",
            "source_name": "fixture_docs",
            "claim_type": "config_key",
            "claim": "Fixture docs mention `gateway.experimentalMediaTimeoutSeconds`.",
            "confidence": 0.68,
            "local_validation": "not_checked",
            "recommended_next_probe_names": ["configs"],
        },
    )

    state = synthesize_findings(validate_findings(state))
    plan = build_fix_plan(state)

    assert state["facts"].get("matched_rules", []) == []
    assert findings_by_type(state, "local_mismatch")
    assert state["facts"]["synthesis"]["root_cause_candidates"]
    assert state["facts"]["synthesis"]["fix_candidates"]
    assert plan["steps"][0]["source"] == "fix_candidate"


def test_upstream_issue_only_fixture_does_not_create_concrete_fix(monkeypatch):
    monkeypatch.setenv("OCFIX_OPENCLAW_STATE_DIRS", "")
    state = fixture_state("openclaw-upstream-issue-only")
    state["observations"] = [probe_recent_sessions(state)]
    state["ran_probes"] = ["recent_sessions"]
    state = add_finding(
        state,
        {
            "source_type": "web",
            "source_name": "fixture_issue",
            "claim_type": "known_issue",
            "claim": "GitHub issue ABCDE_FROB_999 FGHIJ_MELT_888 KLMNO_MARK_777.",
            "confidence": 0.55,
            "local_validation": "not_checked",
            "recommended_next_probe_names": ["local_search"],
        },
    )

    state = synthesize_findings(validate_findings(state))
    plan = build_fix_plan(state)

    assert state["facts"]["synthesis"]["fix_candidates"] == []
    assert state["facts"]["synthesis"]["root_cause_candidates"] == []
    assert "local_search probe has not run for finding fnd-001" in state["facts"]["synthesis"]["missing_evidence"]
    assert plan["steps"][0]["source"] == "fallback"
    assert plan["steps"][0]["action_type"] == "manual-review"


def test_fixed_in_newer_version_fixture_surfaces_version_signal_without_config_fix(monkeypatch):
    monkeypatch.setenv("OCFIX_OPENCLAW_STATE_DIRS", "")
    state = fixture_state("openclaw-fixed-in-newer-version")
    state["observations"] = [{"name": "versions", "results": []}]
    state["ran_probes"] = ["versions"]
    state = add_finding(
        state,
        {
            "source_type": "web",
            "source_name": "fixture_changelog",
            "claim_type": "version_signal",
            "claim": "OpenClaw changelog says gateway timeout is fixed in 2026.5.8.",
            "confidence": 0.62,
            "local_validation": "not_checked",
            "risk_level": "medium",
            "recommended_next_probe_names": ["versions"],
        },
    )

    state = synthesize_findings(validate_findings(state))
    plan = build_fix_plan(state)

    assert findings_from_state(state)[0]["local_validation"] == "confirmed"
    assert state["facts"]["synthesis"]["root_cause_candidates"]
    assert state["facts"]["synthesis"]["fix_candidates"] == []
    assert plan["steps"][0]["source"] == "fallback"
    assert plan["steps"][0]["action_type"] == "manual-review"


def test_adaptive_fixture_metadata_is_loadable():
    expected = {
        "openclaw-media-image-missing-config",
        "openclaw-new-upstream-config-key",
        "openclaw-upstream-issue-only",
        "openclaw-fixed-in-newer-version",
    }
    for name in expected:
        fixture = FIXTURE_ROOT / name
        metadata = json.loads((fixture / "fixture.json").read_text(encoding="utf-8"))
        context = load_fixture_context(fixture)
        assert metadata["id"] == name
        assert context["problem"].strip()
        assert context["state_dirs"]
