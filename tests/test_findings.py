from findings import add_finding, finding_ids_for_source, findings_by_type, findings_from_state


def test_add_finding_assigns_stable_ids_and_defaults():
    state = {"facts": {}}

    state = add_finding(
        state,
        {
            "source_type": "web",
            "source_name": "openclaw_docs_pages",
            "claim_type": "config_key",
            "claim": "Docs mention tools.media.image.",
            "confidence": 1.5,
            "evidence_refs": ["ev-001"],
            "recommended_next_probe_names": ["openclaw_media_image_config"],
        },
    )
    state = add_finding(
        state,
        {
            "source_type": "local",
            "source_name": "openclaw_media_image_config",
            "claim_type": "local_mismatch",
            "claim": "tools.media.image is missing locally.",
            "local_validation": "confirmed",
        },
    )

    findings = findings_from_state(state)

    assert [finding["id"] for finding in findings] == ["fnd-001", "fnd-002"]
    assert findings[0]["confidence"] == 1.0
    assert findings[0]["local_validation"] == "not_checked"
    assert findings[0]["risk_level"] == "low"
    assert findings[1]["local_validation"] == "confirmed"


def test_findings_filter_by_type_and_source():
    state = {"facts": {}}
    state = add_finding(state, {"source_name": "docs", "claim_type": "config_key", "claim": "A"})
    state = add_finding(state, {"source_name": "issues", "claim_type": "known_issue", "claim": "B"})

    assert [finding["claim"] for finding in findings_by_type(state, "config_key")] == ["A"]
    assert finding_ids_for_source(state, "issues") == ["fnd-002"]
