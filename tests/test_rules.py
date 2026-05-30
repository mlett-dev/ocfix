from rules import (
    flatten_rule_probes,
    load_rules,
    rule_matches,
    run_rule_tests,
    validate_rule_candidate,
    validate_rule_schema,
    validate_rules,
)


def test_rule_matches_any_all_and_context_terms_case_insensitive():
    rule = {
        "triggers": {
            "any": ["matrix-js-sdk"],
            "all": ["cannot find package"],
            "context": ["openclaw"],
        }
    }

    assert rule_matches(rule, "OpenClaw startup failed: Cannot find package 'matrix-js-sdk'")


def test_rule_does_not_match_invalid_or_empty_rules():
    assert not rule_matches({"_error": "bad yaml"}, "openclaw")
    assert not rule_matches({"triggers": {}}, "openclaw")


def test_flatten_rule_probes_preserves_order_and_removes_duplicates():
    matched = [
        {"probes": ["versions", "npm_package"]},
        {"probes": ["npm_package", "node_module_resolution"]},
    ]

    assert flatten_rule_probes(matched) == ["versions", "npm_package", "node_module_resolution"]


def valid_rule():
    return {
        "id": "example-rule",
        "title": "Example rule",
        "category": "example",
        "priority": "high",
        "risk": "medium",
        "triggers": {"any": ["Cannot find package"], "context": ["openclaw"]},
        "probes": ["npm_package"],
        "recommended_fix": {"type": "manual-review", "summary": "Review evidence before changing anything."},
        "tests": {
            "positive": [{"name": "matches", "text": "OpenClaw failed: Cannot find package 'x'"}],
            "negative": [{"name": "does-not-match", "text": "Cannot find package 'x'"}],
        },
    }


def test_validate_rule_schema_accepts_complete_rule():
    assert validate_rule_schema(valid_rule()) == []


def test_validate_rule_schema_requires_tests_and_triggers():
    rule = valid_rule()
    rule.pop("tests")
    rule["triggers"] = {}

    errors = validate_rule_schema(rule)

    assert any("tests" in error for error in errors)
    assert any("at least one trigger" in error for error in errors)


def test_validate_rule_candidate_requires_false_positive_risks():
    candidate = valid_rule()

    errors = validate_rule_candidate(candidate)

    assert any("false_positive_risks" in error for error in errors)

    candidate["false_positive_risks"] = ["May match generic package-manager output outside OpenClaw."]

    assert validate_rule_candidate(candidate) == []


def test_run_rule_tests_reports_positive_and_negative_cases():
    result = run_rule_tests(valid_rule())

    assert result["ok"] is True
    assert len(result["cases"]) == 2


def test_validate_rules_summarizes_schema_and_test_failures():
    good = valid_rule()
    bad = valid_rule()
    bad["id"] = "bad-rule"
    bad["tests"]["negative"][0]["text"] = "OpenClaw failed: Cannot find package 'x'"

    result = validate_rules([good, bad])

    assert result["rules_checked"] == 2
    assert result["ok"] is False
    assert result["test_failures"]


def test_active_rule_catalog_has_valid_schema_and_embedded_tests():
    result = validate_rules(load_rules())

    assert result["ok"] is True
    assert result["rules_checked"] >= 10


def test_media_image_timeout_rule_matches_openclaw_timeout():
    rules = {rule["id"]: rule for rule in load_rules()}
    rule = rules["openclaw-media-image-timeout"]

    assert rule_matches(
        rule,
        "OpenClaw media-understanding image failed: image description timed out after 59386ms; Native image: dropped 1 image(s) after sanitization (prompt:images)",
    )
    assert not rule_matches(rule, "OpenClaw Cannot find package 'matrix-js-sdk'")
