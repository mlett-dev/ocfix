from finding_validation import validate_findings
from findings import add_finding, findings_by_type, findings_from_state


def test_validate_config_key_finding_confirms_present_media_image_config():
    state = {"facts": {}, "observations": []}
    state = add_finding(
        state,
        {
            "source_type": "web",
            "source_name": "openclaw_docs_pages",
            "claim_type": "config_key",
            "claim": "Docs mention `tools.media.image.timeoutSeconds`.",
        },
    )
    state["observations"] = [
        {
            "name": "openclaw_media_image_config",
            "files": [
                {
                    "parse_ok": True,
                    "status": "ok",
                    "missing_paths": [],
                    "tools_media_image_present": True,
                }
            ],
        }
    ]

    result = validate_findings(state)

    assert findings_from_state(result)[0]["local_validation"] == "confirmed"
    assert findings_by_type(result, "local_mismatch") == []


def test_validate_config_key_finding_marks_missing_key_and_adds_local_mismatch():
    state = {"facts": {}, "observations": []}
    state = add_finding(
        state,
        {
            "source_type": "web",
            "source_name": "openclaw_docs_pages",
            "claim_type": "config_key",
            "claim": "Docs mention `tools.media.image.timeoutSeconds`.",
        },
    )
    state["observations"] = [
        {
            "name": "openclaw_media_image_config",
            "files": [
                {
                    "parse_ok": True,
                    "status": "missing_image_config",
                    "missing_paths": ["tools.media.image"],
                    "tools_media_image_present": False,
                }
            ],
        }
    ]

    result = validate_findings(state)
    findings = findings_from_state(result)

    assert findings[0]["local_validation"] == "contradicted"
    mismatches = findings_by_type(result, "local_mismatch")
    assert len(mismatches) == 1
    assert mismatches[0]["local_validation"] == "confirmed"
    assert "tools.media.image.timeoutSeconds" in mismatches[0]["claim"]


def test_validate_config_key_finding_stays_not_checked_without_local_probe():
    state = {"facts": {}, "observations": []}
    state = add_finding(
        state,
        {
            "source_type": "web",
            "source_name": "openclaw_docs_pages",
            "claim_type": "config_key",
            "claim": "Docs mention `tools.media.image.timeoutSeconds`.",
        },
    )

    result = validate_findings(state)

    assert findings_from_state(result)[0]["local_validation"] == "not_checked"


def test_validate_version_signal_confirms_when_versions_probe_ran():
    state = {"facts": {}, "observations": [{"name": "versions", "results": []}]}
    state = add_finding(
        state,
        {
            "source_type": "web",
            "source_name": "openclaw_registry_versions",
            "claim_type": "version_signal",
            "claim": "npm registry shows latest OpenClaw `2026.5.8` while installed version is 2026.5.7.",
        },
    )

    result = validate_findings(state)

    assert findings_from_state(result)[0]["local_validation"] == "confirmed"
