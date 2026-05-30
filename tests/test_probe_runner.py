from ocfix_probes import ProbeSpec, append_probe_result, run_probe


def test_run_probe_wraps_exceptions_as_probe_error_with_metadata():
    def failing_probe(state):
        raise RuntimeError("token=secret-value failed")

    registry = {
        "failing": ProbeSpec(
            name="failing",
            description="Failing probe",
            fn=failing_probe,
            kind="local",
            read_only=True,
            risk_level="low",
        )
    }

    result = run_probe(registry, "failing", {"thread_id": "t1"}, redact=lambda text: text.replace("secret-value", "<REDACTED>"))

    assert result["name"] == "failing"
    assert result["probe_error"] is True
    assert result["exception_type"] == "RuntimeError"
    assert "secret-value" not in result["error"]
    assert result["_probe"]["name"] == "failing"
    assert result["_probe"]["ok"] is False
    assert result["_probe"]["read_only"] is True


def test_run_probe_reports_unknown_probe():
    result = run_probe({}, "missing", {})

    assert result["name"] == "missing"
    assert result["probe_error"] is True
    assert "unknown probe" in result["error"]


def test_append_probe_result_adds_observation_and_ran_probe_once():
    state = {"observations": [], "ran_probes": ["versions"]}
    result = {"name": "versions", "ok": True}

    updated = append_probe_result(state, "versions", result)

    assert updated["observations"] == [result]
    assert updated["ran_probes"] == ["versions"]
