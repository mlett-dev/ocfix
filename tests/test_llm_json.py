from llm import validate_llm_json_object
from graph import normalize_signature


def test_validate_llm_json_object_accepts_matching_schema():
    data = validate_llm_json_object(
        {"summary": "ok", "items": [], "severity": "low"},
        required={"summary": str, "items": list},
        enum_values={"severity": {"low", "medium", "high"}},
    )

    assert "schema_error" not in data


def test_validate_llm_json_object_reports_missing_type_and_enum_errors():
    data = validate_llm_json_object(
        {"summary": 1, "severity": "critical"},
        required={"summary": str, "items": list},
        enum_values={"severity": {"low", "medium", "high"}},
    )

    assert "schema_error" in data
    assert "summary must be str" in data["schema_error"]
    assert "missing required key: items" in data["schema_error"]
    assert any("severity must be one of" in error for error in data["schema_error"])


def test_normalize_signature_repairs_multi_component_enum_value():
    data = normalize_signature(
        {
            "affected_component": "matrix|ollama",
            "severity": "critical",
            "schema_error": [
                "affected_component must be one of: browser, gateway, matrix, node, npm, ollama, profile, unknown",
                "severity must be one of: high, low, medium",
            ],
        }
    )

    assert data["affected_component"] == "matrix"
    assert data["severity"] == "medium"
    assert "schema_error" not in data
