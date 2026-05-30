from init_config import build_env_text, initialize_env, runtime_dirs_for_home, set_env_value


def test_set_env_value_updates_existing_key_and_appends_missing_key():
    lines = ["OCFIX_HOME=old", "OTHER=1"]

    updated = set_env_value(lines, "OCFIX_HOME", "new")
    updated = set_env_value(updated, "OCFIX_TARGET", "openclaw")

    assert updated == ["OCFIX_HOME=new", "OTHER=1", "OCFIX_TARGET=openclaw"]


def test_build_env_text_applies_selected_values():
    text = build_env_text(
        "OCFIX_HOME=~/ai/ocfix\nOCFIX_ENABLE_WEB=0\n",
        home="/tmp/ocfix",
        target="openclaw",
        profiles="fixture",
        enable_web=True,
        enable_rag=False,
    )

    assert "OCFIX_HOME=/tmp/ocfix" in text
    assert "OCFIX_TARGET=openclaw" in text
    assert "OCFIX_OPENCLAW_PROFILES=fixture" in text
    assert "OCFIX_ENABLE_WEB=1" in text
    assert "OCFIX_ENABLE_RAG=0" in text


def test_initialize_env_skips_existing_file_without_force(tmp_path):
    template = tmp_path / ".env.example"
    template.write_text("OCFIX_HOME=~/ai/ocfix\n", encoding="utf-8")
    env_path = tmp_path / ".env"
    env_path.write_text("existing=1\n", encoding="utf-8")

    result = initialize_env(env_path=env_path, template_path=template, home=str(tmp_path / "runtime"))

    assert result["status"] == "skipped"
    assert env_path.read_text(encoding="utf-8") == "existing=1\n"


def test_initialize_env_writes_env_and_runtime_dirs_with_force(tmp_path):
    template = tmp_path / ".env.example"
    template.write_text("OCFIX_HOME=~/ai/ocfix\nOCFIX_TARGET=openclaw\n", encoding="utf-8")
    env_path = tmp_path / ".env"
    home = tmp_path / "runtime"

    result = initialize_env(
        env_path=env_path,
        template_path=template,
        force=True,
        home=str(home),
        target="openclaw",
        profiles="fixture",
        fixture_dir="examples/fixtures/openclaw-npm-missing",
    )

    assert result["status"] == "written"
    assert f"OCFIX_HOME={home}" in env_path.read_text(encoding="utf-8")
    assert "OCFIX_OPENCLAW_PROFILES=fixture" in env_path.read_text(encoding="utf-8")
    assert "OCFIX_FIXTURE_DIR=examples/fixtures/openclaw-npm-missing" in env_path.read_text(encoding="utf-8")
    for path in runtime_dirs_for_home(str(home)):
        assert path.is_dir()
