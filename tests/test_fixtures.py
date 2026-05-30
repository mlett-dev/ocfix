import json
from pathlib import Path

import cli as cli_module
from cli import build_demo_report, build_initial_state, load_fixture_context, run_fixture_probe_sequence
from common import openclaw_state_dirs
from probes.local import (
    npm_openclaw_dir,
    probe_configs,
    probe_local_search,
    probe_openclaw_media_image_config,
    probe_recent_sessions,
)
from state import extract_npm_package_from_text


def test_openclaw_npm_missing_fixture_is_probe_readable(monkeypatch):
    monkeypatch.setenv("OCFIX_OPENCLAW_STATE_DIRS", "")

    root = Path("examples/fixtures/openclaw-npm-missing")
    metadata = json.loads((root / "fixture.json").read_text())
    problem = (root / metadata["problem_file"]).read_text()
    state_dir = (root / metadata["state_dirs"][0]).resolve()

    state = {
        "user_problem": problem,
        "signature": {"search_terms": [metadata["expected_package"], "ERR_MODULE_NOT_FOUND"]},
        "openclaw_state_dirs": [str(state_dir)],
        "observations": [],
    }

    sessions = probe_recent_sessions(state)
    configs = probe_configs(state)
    search = probe_local_search(state)

    assert extract_npm_package_from_text(problem) == metadata["expected_package"]
    assert len(sessions["files"]) == 1
    assert len(configs["files"]) == 2
    assert search["hits"]
    assert (root / metadata["openclaw_package_dir"] / "package.json").is_file()
    assert (root / metadata["openclaw_package_dir"] / "dist/plugins/matrix/index.mjs").is_file()


def test_openclaw_media_image_config_probe_reports_missing_image_config(tmp_path):
    state_dir = tmp_path / "openclaw"
    state_dir.mkdir()
    (state_dir / "openclaw.json").write_text(
        json.dumps(
            {
                "tools": {"media": {"audio": {"enabled": True}}},
                "agents": {"defaults": {"imageModel": "ollama/qwen3.5:122b-a10b"}},
            }
        ),
        encoding="utf-8",
    )

    result = probe_openclaw_media_image_config({"openclaw_state_dirs": [str(state_dir)]})

    assert result["overall_status"] == "needs_attention"
    assert result["files"][0]["status"] == "missing_image_config"
    assert "tools.media.image" in result["files"][0]["missing_paths"]


def test_openclaw_media_image_config_probe_accepts_complete_config(tmp_path):
    state_dir = tmp_path / "openclaw"
    state_dir.mkdir()
    (state_dir / "openclaw.json").write_text(
        json.dumps(
            {
                "tools": {
                    "media": {
                        "image": {
                            "enabled": True,
                            "timeoutSeconds": 180,
                            "maxChars": 1000,
                            "maxBytes": 10485760,
                            "models": [
                                {
                                    "type": "provider",
                                    "provider": "ollama",
                                    "model": "qwen3.5:122b-a10b",
                                    "capabilities": ["image"],
                                }
                            ],
                        }
                    }
                },
                "agents": {"defaults": {"imageModel": "ollama/qwen3.5:122b-a10b"}},
            }
        ),
        encoding="utf-8",
    )

    result = probe_openclaw_media_image_config({"openclaw_state_dirs": [str(state_dir)]})

    assert result["overall_status"] == "ok"
    assert result["files"][0]["status"] == "ok"
    assert result["files"][0]["models"][0]["provider"] == "ollama"


def test_fixture_context_builds_state_paths(monkeypatch):
    monkeypatch.setenv("OCFIX_OPENCLAW_STATE_DIRS", "")

    root = Path("examples/fixtures/openclaw-npm-missing")
    context = load_fixture_context(root)
    state = build_initial_state(
        context["problem"],
        max_rounds=0,
        thread_id="demo-test",
        profiles="fixture",
        state_dirs=None,
        web=False,
        rag=False,
        rag_auto_index=False,
        fixture_context=context,
        use_env_defaults=False,
    )

    assert state["thread_id"] == "demo-test"
    assert state["target"] == "openclaw"
    assert state["openclaw_profiles"] == ["fixture"]
    assert state["openclaw_state_dirs"] == [str((root / "state/openclaw").resolve())]
    assert state["npm_root"] == str((root / "npm-global/lib/node_modules").resolve())
    assert state["openclaw_package_dir"] == str((root / "npm-global/lib/node_modules/openclaw").resolve())
    assert state["enable_web"] is False
    assert state["enable_rag"] is False
    assert state["rag_auto_index"] is False
    assert state["facts"]["fixture"]["expected_package"] == "matrix-js-sdk"
    assert npm_openclaw_dir(state) == (root / "npm-global/lib/node_modules/openclaw").resolve()


def test_fixture_state_dirs_override_environment_scan_scope(monkeypatch, tmp_path):
    env_state_dir = tmp_path / ".openclaw-real"
    env_state_dir.mkdir()
    monkeypatch.setenv("OCFIX_OPENCLAW_STATE_DIRS", str(env_state_dir))

    root = Path("examples/fixtures/openclaw-npm-missing")
    context = load_fixture_context(root)
    state = build_initial_state(
        context["problem"],
        max_rounds=0,
        thread_id="demo-test",
        profiles="fixture",
        state_dirs=None,
        web=False,
        rag=False,
        rag_auto_index=False,
        fixture_context=context,
        use_env_defaults=False,
    )

    assert openclaw_state_dirs(state) == [(root / "state/openclaw").resolve()]


def test_local_search_respects_explicit_scan_roots(tmp_path):
    allowed = tmp_path / "allowed"
    blocked = tmp_path / "blocked"
    allowed.mkdir()
    blocked.mkdir()
    (allowed / "allowed.log").write_text("OpenClaw Cannot find package 'matrix-js-sdk'\n", encoding="utf-8")
    (blocked / "blocked.log").write_text("OpenClaw Cannot find package 'matrix-js-sdk'\n", encoding="utf-8")
    state = {
        "user_problem": "OpenClaw Cannot find package 'matrix-js-sdk'",
        "openclaw_state_dirs": [str(allowed), str(blocked)],
        "scan_roots": [str(allowed)],
    }

    result = probe_local_search(state)

    assert result["searched_roots"] == [str(allowed)]
    assert result["hits"]
    assert all("blocked.log" not in hit["path"] for hit in result["hits"])


def test_temp_fixture_runs_offline_demo_probe_flow(monkeypatch, tmp_path):
    monkeypatch.setenv("OCFIX_OPENCLAW_STATE_DIRS", "")
    monkeypatch.setattr(cli_module, "REPORT_DIR", tmp_path / "reports")

    fixture = tmp_path / "fixture"
    state_dir = fixture / "state/openclaw"
    session_dir = state_dir / "agents/matrix/sessions"
    openclaw_dir = fixture / "npm-global/lib/node_modules/openclaw"
    (openclaw_dir / "dist/plugins/matrix").mkdir(parents=True)
    session_dir.mkdir(parents=True)

    metadata = {
        "id": "temp-npm-missing",
        "title": "Temp missing npm dependency",
        "problem_file": "problem.txt",
        "expected_category": "npm/module resolution",
        "expected_package": "matrix-js-sdk",
        "state_dirs": ["state/openclaw"],
        "npm_root": "npm-global/lib/node_modules",
        "openclaw_package_dir": "npm-global/lib/node_modules/openclaw",
        "contains_private_data": False,
    }
    (fixture / "fixture.json").write_text(json.dumps(metadata), encoding="utf-8")
    (fixture / "problem.txt").write_text(
        "OpenClaw Matrix plugin fails with ERR_MODULE_NOT_FOUND: Cannot find package 'matrix-js-sdk'",
        encoding="utf-8",
    )
    (state_dir / "config.json").write_text('{"profile":"fixture"}', encoding="utf-8")
    (session_dir / "session.jsonl").write_text(
        '{"level":"error","message":"Cannot find package \\"matrix-js-sdk\\""}\n',
        encoding="utf-8",
    )
    (openclaw_dir / "package.json").write_text(
        json.dumps({"name": "openclaw", "version": "0.0.0", "dependencies": {}}),
        encoding="utf-8",
    )
    (openclaw_dir / "dist/plugins/matrix/index.mjs").write_text(
        "import 'matrix-js-sdk';\n",
        encoding="utf-8",
    )

    context = load_fixture_context(fixture)
    state = build_initial_state(
        context["problem"],
        max_rounds=0,
        thread_id="temp-fixture-test",
        profiles="fixture",
        state_dirs=None,
        web=False,
        rag=False,
        rag_auto_index=False,
        fixture_context=context,
        use_env_defaults=False,
    )
    state = run_fixture_probe_sequence(
        state,
        ["recent_sessions", "configs", "local_search", "npm_package", "package_dependency_check", "rules"],
    )
    result = build_demo_report(state)

    report_json = json.loads(Path(result["report_json_path"]).read_text(encoding="utf-8"))

    assert result["ran_probes"] == [
        "recent_sessions",
        "configs",
        "local_search",
        "npm_package",
        "package_dependency_check",
        "rules",
    ]
    assert report_json["schema_version"] == "ocfix.report.v1"
    assert report_json["diagnosis"]["matched_rule_ids"]
    assert report_json["fix_plan"]["requires_approval"] is True
