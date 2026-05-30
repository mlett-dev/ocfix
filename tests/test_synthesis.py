from findings import add_finding
from synthesis import synthesize_findings


def test_synthesize_findings_creates_fix_candidate_for_confirmed_local_mismatch():
    state = {"facts": {}, "observations": []}
    state = add_finding(
        state,
        {
            "source_type": "local",
            "source_name": "local_validation",
            "claim_type": "local_mismatch",
            "claim": "Upstream references config key `tools.media.image`, but local config does not show it.",
            "confidence": 0.75,
            "evidence_refs": ["ev-003"],
            "local_validation": "confirmed",
            "risk_level": "medium",
            "recommended_next_probe_names": ["openclaw_media_image_config"],
        },
    )

    result = synthesize_findings(state)
    synthesis = result["facts"]["synthesis"]

    assert synthesis["schema_version"] == "ocfix.synthesis.v1"
    assert synthesis["root_cause_candidates"][0]["title"] == "Lokaler Config-Mismatch"
    assert synthesis["root_cause_candidates"][0]["confidence"] >= 0.8
    assert synthesis["fix_candidates"][0]["action_type"] == "config-review"
    assert synthesis["fix_candidates"][0]["source_finding_ids"] == ["fnd-001"]
    assert result["facts"]["fix_candidates"] == synthesis["fix_candidates"]


def test_synthesize_findings_keeps_web_only_claim_as_missing_evidence():
    state = {"facts": {}, "observations": []}
    state = add_finding(
        state,
        {
            "source_type": "web",
            "source_name": "openclaw_docs_pages",
            "claim_type": "config_key",
            "claim": "Docs mention `tools.media.image.timeoutSeconds`.",
            "confidence": 0.72,
            "local_validation": "not_checked",
            "recommended_next_probe_names": ["openclaw_media_image_config"],
        },
    )

    result = synthesize_findings(state)
    synthesis = result["facts"]["synthesis"]

    assert synthesis["root_cause_candidates"] == []
    assert synthesis["fix_candidates"] == []
    assert synthesis["confidence"] <= 0.55
    assert synthesis["missing_evidence"] == ["openclaw_media_image_config probe has not run for finding fnd-001"]
