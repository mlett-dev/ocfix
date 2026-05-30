from actions import classify_command, command_actions_from_fix_plan, evaluate_plan_application, fix_plan_id


def test_classify_command_allows_bounded_read_only_checks():
    assert classify_command(["which", "node"]) == ("low", False, "which is allowed as a read-only check")
    assert classify_command(["systemctl", "status", "openclaw.service"])[0:2] == ("low", False)
    assert classify_command(["npm", "ls", "-g", "openclaw"])[0:2] == ("low", False)
    assert classify_command(["ollama", "list"])[0:2] == ("low", False)


def test_classify_command_requires_approval_for_mutating_commands():
    assert classify_command(["npm", "install", "-g", "matrix-js-sdk"])[0:2] == ("medium", True)
    assert classify_command(["systemctl", "restart", "openclaw.service"])[0:2] == ("high", True)
    assert classify_command(["rm", "-rf", "/tmp/example"])[0:2] == ("high", True)
    assert classify_command(["chmod", "777", "/tmp/example"])[0:2] == ("high", True)


def test_classify_command_blocks_shell_metacharacters():
    risk, requires_approval, reason = classify_command(["sh", "-c", "echo ok; rm -rf /"])

    assert risk == "high"
    assert requires_approval is True
    assert "shell metacharacters" in reason


def test_evaluate_plan_application_blocks_risky_actions_without_approval():
    plan = {
        "schema_version": "ocfix.fix_plan.v1",
        "risk_level": "medium",
        "requires_approval": True,
        "source_rules": ["npm-missing-global-dependency"],
        "steps": [
            {
                "id": "install-package",
                "title": "Install missing package",
                "summary": "Install package only after approval.",
                "risk_level": "medium",
                "requires_approval": True,
                "commands": [["npm", "install", "-g", "matrix-js-sdk"]],
            }
        ],
    }

    evaluation = evaluate_plan_application(plan)

    assert evaluation["status"] == "blocked"
    assert evaluation["approval_required"] is True
    assert evaluation["execution_enabled"] is False
    assert evaluation["actions"][0]["status"] == "blocked"
    assert evaluation["approval_hint"] == f"rerun with --approve {fix_plan_id(plan)}"


def test_evaluate_plan_application_accepts_matching_approval_but_stays_dry_run():
    plan = {
        "schema_version": "ocfix.fix_plan.v1",
        "risk_level": "medium",
        "requires_approval": True,
        "source_rules": ["npm-missing-global-dependency"],
        "steps": [
            {
                "id": "install-package",
                "risk_level": "medium",
                "requires_approval": True,
                "commands": [["npm", "install", "-g", "matrix-js-sdk"]],
            }
        ],
    }

    evaluation = evaluate_plan_application(plan, approve=fix_plan_id(plan))

    assert evaluation["status"] == "dry_run"
    assert evaluation["approved"] is True
    assert evaluation["execution_enabled"] is False
    assert evaluation["actions"][0]["status"] == "dry_run"


def test_command_actions_from_fix_plan_inherits_step_risk():
    plan = {
        "steps": [
            {
                "id": "read-only-step",
                "risk_level": "medium",
                "requires_approval": True,
                "commands": [["which", "node"]],
            }
        ]
    }

    actions = command_actions_from_fix_plan(plan)

    assert actions[0]["risk_level"] == "medium"
    assert actions[0]["requires_approval"] is True
