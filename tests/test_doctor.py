from doctor import build_doctor_report, check_status, command_check, module_check


def test_check_status_distinguishes_ok_warning_and_fail():
    assert check_status(True) == "ok"
    assert check_status(False, warning=True) == "warning"
    assert check_status(False) == "fail"


def test_module_check_reports_required_module():
    result = module_check("json", "json")

    assert result["status"] == "ok"
    assert result["ok"] is True


def test_command_check_marks_missing_optional_command_as_warning():
    result = command_check("definitely-not-an-ocfix-command")

    assert result["status"] == "warning"
    assert result["ok"] is False
    assert result["required"] is False


def test_build_doctor_report_has_core_sections(monkeypatch):
    monkeypatch.setenv("OCFIX_OPENCLAW_STATE_DIRS", "")

    report = build_doctor_report({"openclaw_state_dirs": []})

    assert report["schema_version"] == "ocfix.doctor.v1"
    assert report["status"] in {"ok", "warning", "fail"}
    assert report["python"]["status"] == "ok"
    assert report["modules"]
    assert report["commands"]
    assert report["runtime_paths"]
    assert isinstance(report["privacy"]["web_enabled_by_default"], bool)
