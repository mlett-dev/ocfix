import cli as cli_module
from cli import build_demo_report


def test_demo_report_keeps_expected_section_order(monkeypatch, tmp_path):
    monkeypatch.setattr(cli_module, "REPORT_DIR", tmp_path / "reports")
    state = {
        "thread_id": "demo-snapshot",
        "user_problem": "OpenClaw fails with Cannot find package 'matrix-js-sdk'",
        "facts": {
            "fixture": {
                "id": "snapshot-fixture",
                "title": "Snapshot Fixture",
                "expected_category": "npm/module resolution",
                "expected_package": "matrix-js-sdk",
                "contains_private_data": False,
            },
            "matched_rules": [
                {
                    "id": "npm-missing-global-dependency",
                    "title": "Missing npm dependency",
                    "category": "npm-resolution",
                    "risk": "medium",
                    "recommended_fix": {
                        "type": "manual-review",
                        "summary": "Review missing dependency evidence before changing anything.",
                    },
                }
            ],
        },
        "observations": [{"name": "rules", "matched_rules": [{"id": "npm-missing-global-dependency"}]}],
        "ran_probes": ["rules"],
    }

    result = build_demo_report(state)

    headings = [line for line in result["report"].splitlines() if line.startswith("#")]

    assert headings == [
        "# OCFix Demo Report: Snapshot Fixture",
        "## Demo Fixture",
        "## Problem",
        "## Deterministische Diagnose",
        "## Ausgeführte Probes",
        "## Kompakte Evidenz",
        "## Evidence Items",
        "## Strukturierte Diagnose",
        "## Strukturierter Fix-Plan",
        "## Erwarteter Befund",
    ]
    assert "Riskante Änderungen: nicht ausgeführt" in result["report"]
    assert "Nächster sicherer Schritt" in result["report"]
