from fix_plan import build_fix_plan, max_risk, normalize_risk


def test_normalize_risk_defaults_unknown_values_to_medium():
    assert normalize_risk("critical") == "high"
    assert normalize_risk("normal") == "medium"
    assert normalize_risk("low") == "low"
    assert normalize_risk("surprising") == "medium"


def test_max_risk_returns_highest_risk():
    assert max_risk(["low", "medium", "high"]) == "high"
    assert max_risk(["low"]) == "low"
    assert max_risk([]) == "medium"


def test_build_fix_plan_from_matched_rule_requires_approval_for_medium_risk():
    state = {
        "user_problem": "OpenClaw reports Cannot find package 'matrix-js-sdk'",
        "facts": {
            "matched_rules": [
                {
                    "id": "npm-missing-global-dependency",
                    "title": "Fehlende npm-Abhaengigkeit",
                    "category": "npm-resolution",
                    "priority": "high",
                    "risk": "medium",
                    "recommended_fix": {
                        "type": "manual-review",
                        "summary": "Paket pruefen und Installation nur nach Freigabe planen.",
                    },
                }
            ]
        },
        "ran_probes": ["recent_sessions", "rules"],
        "observations": [],
    }

    plan = build_fix_plan(state)

    assert plan["schema_version"] == "ocfix.fix_plan.v1"
    assert plan["status"] == "draft"
    assert plan["risk_level"] == "medium"
    assert plan["requires_approval"] is True
    assert plan["source_rules"] == ["npm-missing-global-dependency"]
    assert plan["steps"][0]["source_rule_id"] == "npm-missing-global-dependency"
    assert plan["steps"][0]["package"] == "matrix-js-sdk"
    assert plan["steps"][0]["requires_approval"] is True
    assert plan["verification"][0]["risk_level"] == "low"


def test_build_fix_plan_fallback_is_read_only_when_no_rule_matches():
    state = {
        "user_problem": "OpenClaw has an unclear startup failure",
        "signature": {"search_terms": ["startup"], "error_terms": ["unknown"]},
        "facts": {},
        "ran_probes": [],
        "observations": [],
    }

    plan = build_fix_plan(state)

    assert plan["risk_level"] == "low"
    assert plan["requires_approval"] is False
    assert plan["steps"][0]["source"] == "fallback"
    assert plan["steps"][0]["action_type"] == "manual-review"


def test_build_fix_plan_for_media_timeout_avoids_npm_package_verification():
    state = {
        "user_problem": "OpenClaw media-understanding image description timed out after 59386ms",
        "signature": {
            "error_terms": ["image description timed out after 59386ms", "prompt:images"],
            "search_terms": ["openclaw media-understanding timeout"],
        },
        "facts": {
            "matched_rules": [
                {
                    "id": "openclaw-media-image-timeout",
                    "title": "OpenClaw Media-Image-Konfiguration fehlt oder timeoutet",
                    "category": "openclaw-media",
                    "risk": "medium",
                    "recommended_fix": {
                        "type": "openclaw-media-image-config-review",
                        "summary": "tools.media.image prüfen.",
                    },
                }
            ]
        },
        "ran_probes": ["recent_sessions", "openclaw_media_image_config", "rules"],
        "observations": [],
    }

    plan = build_fix_plan(state)

    assert plan["risk_level"] == "medium"
    assert plan["requires_approval"] is True
    assert plan["steps"][0]["package"] == ""
    assert "sharp" not in str(plan)
    assert plan["verification"][0]["id"] == "verify-media-config-1"
    assert "Node-/npm" not in plan["verification"][0]["summary"]


def test_build_fix_plan_prefers_fix_candidates_over_rules():
    state = {
        "user_problem": "OpenClaw media-understanding timeout",
        "facts": {
            "fix_candidates": [
                {
                    "id": "fix-001",
                    "title": "Lokalen Media-Image-Config-Mismatch beheben",
                    "summary": "tools.media.image fehlt lokal.",
                    "source_finding_ids": ["fnd-002"],
                    "evidence_ids": ["ev-004"],
                    "preconditions": ["openclaw_media_image_config reported missing_image_config"],
                    "risk_level": "medium",
                    "requires_approval": True,
                    "action_type": "config-review",
                    "local_validation": "confirmed",
                    "verification": [
                        "openclaw_media_image_config erneut ausführen.",
                        "Media-Timeout-Logs erneut prüfen.",
                    ],
                }
            ],
            "matched_rules": [
                {
                    "id": "openclaw-media-image-timeout",
                    "title": "Regel-Fallback",
                    "category": "openclaw-media",
                    "risk": "medium",
                    "recommended_fix": {
                        "type": "manual-review",
                        "summary": "Regel sollte hier nicht den ersten Step liefern.",
                    },
                }
            ],
        },
        "ran_probes": ["rules", "openclaw_media_image_config"],
        "observations": [],
    }

    plan = build_fix_plan(state)

    assert plan["risk_level"] == "medium"
    assert plan["requires_approval"] is True
    assert plan["source_rules"] == ["openclaw-media-image-timeout"]
    assert plan["steps"][0]["source"] == "fix_candidate"
    assert plan["steps"][0]["title"] == "Lokalen Media-Image-Config-Mismatch beheben"
    assert plan["steps"][0]["action_type"] == "config-review"
    assert "Source finding: fnd-002" in plan["steps"][0]["evidence"]
    assert plan["verification"][0]["source"] == "fix_candidate"
    assert "Media-Timeout-Logs erneut prüfen" in plan["verification"][0]["summary"]


def test_build_fix_plan_without_candidate_keeps_rule_template_path():
    state = {
        "user_problem": "OpenClaw reports Cannot find package 'matrix-js-sdk'",
        "facts": {
            "synthesis": {
                "schema_version": "ocfix.synthesis.v1",
                "fix_candidates": [],
            },
            "matched_rules": [
                {
                    "id": "npm-missing-global-dependency",
                    "title": "Fehlende npm-Abhaengigkeit",
                    "category": "npm-resolution",
                    "risk": "medium",
                    "recommended_fix": {
                        "type": "manual-review",
                        "summary": "Paket pruefen und Installation nur nach Freigabe planen.",
                    },
                }
            ],
        },
        "ran_probes": ["recent_sessions", "rules"],
        "observations": [],
    }

    plan = build_fix_plan(state)

    assert plan["steps"][0]["source"] == "matched_rule"
    assert plan["steps"][0]["source_rule_id"] == "npm-missing-global-dependency"
    assert plan["steps"][0]["package"] == "matrix-js-sdk"


def test_build_fix_plan_with_web_only_finding_stays_read_only():
    state = {
        "user_problem": "OpenClaw has a new unknown error",
        "signature": {"search_terms": ["new upstream config"], "error_terms": ["unknown"]},
        "facts": {
            "findings": [
                {
                    "id": "fnd-001",
                    "source_type": "web",
                    "source_name": "openclaw_docs_pages",
                    "claim_type": "config_key",
                    "claim": "Docs mention a possible config key.",
                    "confidence": 0.7,
                    "local_validation": "not_checked",
                    "recommended_next_probe_names": ["configs"],
                }
            ],
            "synthesis": {
                "schema_version": "ocfix.synthesis.v1",
                "fix_candidates": [],
                "missing_evidence": ["configs probe has not run for finding fnd-001"],
            },
        },
        "ran_probes": [],
        "observations": [],
    }

    plan = build_fix_plan(state)

    assert plan["risk_level"] == "low"
    assert plan["requires_approval"] is False
    assert plan["steps"][0]["source"] == "fallback"
    assert plan["steps"][0]["action_type"] == "manual-review"
