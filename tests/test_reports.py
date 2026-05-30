from fix_plan import build_fix_plan
from findings import add_finding
from reports import (
    build_debug_preamble,
    build_diagnosis_result,
    build_evidence_items,
    build_evidence_summary,
    build_report_json,
    build_report_prompt,
    build_report_sections,
    build_source_quality,
)
from synthesis import synthesize_findings


def test_build_evidence_items_assigns_stable_ids_and_probe_sources():
    state = {
        "observations": [
            {
                "name": "recent_sessions",
                "files": [{"path": "/tmp/session.jsonl", "tail": "ERR_MODULE_NOT_FOUND matrix-js-sdk"}],
            },
            {
                "name": "rules",
                "matched_rules": [{"id": "npm-missing-global-dependency"}],
            },
        ]
    }

    items = build_evidence_items(state, timestamp="2026-05-07T00:00:00")

    assert [item["id"] for item in items] == ["ev-001", "ev-002"]
    assert items[0]["source"] == "local_probe"
    assert items[0]["probe"] == "recent_sessions"
    assert items[0]["confidence_impact"] == "high"
    assert items[1]["source"] == "rules"
    assert "npm-missing-global-dependency" in items[1]["excerpt"]


def test_build_diagnosis_result_references_evidence_and_fix_plan():
    state = {
        "user_problem": "OpenClaw reports Cannot find package 'matrix-js-sdk'",
        "facts": {
            "matched_rules": [
                {
                    "id": "npm-missing-global-dependency",
                    "title": "Missing npm dependency",
                    "category": "npm-resolution",
                    "risk": "medium",
                    "recommended_fix": {},
                }
            ]
        },
        "ran_probes": ["node_module_resolution", "package_dependency_check", "rules"],
        "observations": [{"name": "rules", "matched_rules": [{"id": "npm-missing-global-dependency"}]}],
    }
    fix_plan = build_fix_plan(state)
    evidence = build_evidence_items(state, timestamp="2026-05-07T00:00:00")

    result = build_diagnosis_result(state, evidence, fix_plan)

    assert result["schema_version"] == "ocfix.diagnosis_result.v1"
    assert result["root_cause"] == "Missing npm dependency"
    assert result["confidence"] == 0.78
    assert result["evidence_ids"] == ["ev-001"]
    assert result["matched_rule_ids"] == ["npm-missing-global-dependency"]
    assert result["fix_plan_id"].startswith("plan-")
    assert result["missing_evidence"] == []


def test_build_diagnosis_result_reads_rules_from_observations():
    state = {
        "user_problem": "OpenClaw reports Cannot find package 'matrix-js-sdk'",
        "facts": {},
        "ran_probes": ["node_module_resolution", "package_dependency_check", "rules"],
        "observations": [
            {
                "name": "rules",
                "matched_rules": [
                    {
                        "id": "matrix-js-sdk-missing",
                        "title": "Matrix plugin cannot load matrix-js-sdk",
                        "category": "openclaw-matrix",
                        "risk": "medium",
                        "recommended_fix": {},
                    }
                ],
            }
        ],
    }
    fix_plan = build_fix_plan(state)
    evidence = build_evidence_items(state, timestamp="2026-05-07T00:00:00")

    result = build_diagnosis_result(state, evidence, fix_plan)

    assert result["root_cause"] == "Matrix plugin cannot load matrix-js-sdk"
    assert result["matched_rule_ids"] == ["matrix-js-sdk-missing"]
    assert "no diagnostic rule matched" not in result["missing_evidence"]


def test_build_diagnosis_result_for_media_timeout_uses_media_missing_evidence():
    state = {
        "user_problem": "OpenClaw media-understanding image description timed out after 59386ms",
        "signature": {
            "error_terms": ["image description timed out after 59386ms"],
            "search_terms": ["openclaw media-understanding timeout"],
        },
        "facts": {},
        "ran_probes": ["recent_sessions", "rules"],
        "observations": [],
    }
    fix_plan = build_fix_plan(state)
    evidence = build_evidence_items(state, timestamp="2026-05-07T00:00:00")

    result = build_diagnosis_result(state, evidence, fix_plan)

    assert "openclaw_media_image_config probe has not run" in result["missing_evidence"]
    assert "node_module_resolution probe has not run" not in result["missing_evidence"]
    assert "package_dependency_check probe has not run" not in result["missing_evidence"]


def test_build_report_json_contains_machine_readable_sections():
    state = {
        "thread_id": "thread-1",
        "user_problem": "OpenClaw reports Cannot find package 'matrix-js-sdk'",
        "facts": {},
        "observations": [{"name": "recent_sessions", "files": []}],
    }
    state = add_finding(
        state,
        {
            "source_type": "web",
            "source_name": "openclaw_docs_pages",
            "claim_type": "known_issue",
            "claim": "Docs mention this failure mode.",
            "confidence": 0.7,
        },
    )
    state = synthesize_findings(state)
    fix_plan = build_fix_plan(state)
    evidence = build_evidence_items(state, timestamp="2026-05-07T00:00:00")
    diagnosis = build_diagnosis_result(state, evidence, fix_plan)
    state_with_structured_data = {
        **state,
        "fix_plan": fix_plan,
        "evidence_items": evidence,
        "diagnosis_result": diagnosis,
    }
    evidence_summary = build_evidence_summary(state_with_structured_data)

    report_json = build_report_json(
        state_with_structured_data,
        evidence_summary=evidence_summary,
        evidence_items=evidence,
        diagnosis_result=diagnosis,
        fix_plan=fix_plan,
    )

    assert report_json["schema_version"] == "ocfix.report.v1"
    assert report_json["diagnosis"]["evidence_ids"] == ["ev-001"]
    assert report_json["evidence"][0]["id"] == "ev-001"
    assert report_json["fix_plan"]["schema_version"] == "ocfix.fix_plan.v1"
    assert report_json["report_sections"]["schema_version"] == "ocfix.report_sections.v1"
    assert report_json["findings"][0]["id"] == "fnd-001"
    assert report_json["synthesis"]["schema_version"] == "ocfix.synthesis.v1"
    assert report_json["fix_candidates"] == []
    assert report_json["evidence_summary"]["findings"][0]["claim_type"] == "known_issue"
    assert report_json["evidence_summary"]["report_sections"]["schema_version"] == "ocfix.report_sections.v1"
    assert report_json["evidence_summary"]["synthesis"]["schema_version"] == "ocfix.synthesis.v1"
    assert report_json["evidence_summary"]["evidence_items"][0]["id"] == "ev-001"
    assert report_json["source_quality"]["counts"]["local_evidence"] == 1


def test_build_diagnosis_result_prefers_synthesized_root_cause():
    state = {
        "user_problem": "OpenClaw media-understanding timeout",
        "facts": {
            "synthesis": {
                "schema_version": "ocfix.synthesis.v1",
                "root_cause_candidates": [
                    {
                        "id": "cause-001",
                        "title": "Lokaler Config-Mismatch",
                        "summary": "tools.media.image fehlt lokal.",
                        "confidence": 0.86,
                    }
                ],
                "missing_evidence": ["verify image config after fix"],
                "fix_candidates": [],
                "confidence": 0.86,
            }
        },
        "ran_probes": ["rules", "openclaw_media_image_config"],
        "observations": [{"name": "openclaw_media_image_config", "files": []}],
    }
    fix_plan = build_fix_plan(state)
    evidence = build_evidence_items(state, timestamp="2026-05-07T00:00:00")

    result = build_diagnosis_result(state, evidence, fix_plan)

    assert result["root_cause"] == "tools.media.image fehlt lokal."
    assert result["confidence"] == 0.86
    assert result["missing_evidence"] == ["verify image config after fix"]


def test_build_source_quality_separates_local_rag_web_and_rules():
    evidence = [
        {"id": "ev-001", "source": "local_probe"},
        {"id": "ev-002", "source": "rules"},
        {"id": "ev-003", "source": "local_rag"},
        {"id": "ev-004", "source": "web"},
    ]

    quality = build_source_quality(evidence)

    assert quality["counts"] == {
        "local_evidence": 1,
        "rule_evidence": 1,
        "rag_historical_context": 1,
        "web_upstream_context": 1,
        "other": 0,
    }
    assert quality["evidence_ids_by_class"]["web_upstream_context"] == ["ev-004"]


def test_build_report_sections_groups_local_upstream_validation_and_candidates():
    state = {"facts": {}, "observations": [{"name": "recent_sessions", "files": []}]}
    state = add_finding(
        state,
        {
            "source_type": "rag",
            "source_name": "rag_context",
            "claim_type": "config_key",
            "claim": "Historical report references tools.media.image.",
            "local_validation": "not_checked",
        },
    )
    state["facts"]["synthesis"] = {"schema_version": "ocfix.synthesis.v1", "confidence": 0.4}
    state["facts"]["fix_candidates"] = [{"id": "fix-001", "title": "Config prüfen"}]
    evidence = build_evidence_items(state, timestamp="2026-05-07T00:00:00")

    sections = build_report_sections(state, evidence)

    assert sections["schema_version"] == "ocfix.report_sections.v1"
    assert sections["local_facts"][0]["probe"] == "recent_sessions"
    assert sections["upstream_findings"][0]["source_type"] == "rag"
    assert sections["local_validation"][0]["local_validation"] == "not_checked"
    assert sections["synthesis"]["schema_version"] == "ocfix.synthesis.v1"
    assert sections["fix_candidates"][0]["id"] == "fix-001"


def test_report_prompt_requests_productive_sections():
    state = {"user_problem": "problem"}
    prompt = build_report_prompt(state, {"report_sections": {"schema_version": "ocfix.report_sections.v1"}})

    assert "## Lokale Fakten" in prompt["user"]
    assert "## Upstream-Findings" in prompt["user"]
    assert "## Validierung gegen lokale Fakten" in prompt["user"]
    assert "## Synthese" in prompt["user"]
    assert "## Fix-Kandidaten" in prompt["user"]
    assert "report_sections" in prompt["user"]


def test_debug_preamble_omits_full_prompt_text():
    state = {
        "facts": {},
        "observations": [{"name": "recent_sessions"}],
        "ran_probes": ["recent_sessions"],
    }
    preamble = build_debug_preamble(
        state,
        fix_plan={"risk_level": "low", "requires_approval": False, "steps": [], "verification": []},
        diagnosis_result={"summary": "short"},
        prompt_info={"user": "VERY LARGE PROMPT TEXT", "prompt_chars_sent": 123},
    )

    assert "VERY LARGE PROMPT TEXT" not in preamble
    assert "prompt_chars_sent" in preamble
    assert "Full evidence, findings, synthesis and prompt are stored in the JSON report." in preamble
