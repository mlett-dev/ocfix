from pathlib import Path


def test_python_sources_do_not_use_shell_true():
    offenders = []
    for path in Path(".").rglob("*.py"):
        if ".venv" in path.parts or "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        compact_pattern = "shell" + "=True"
        spaced_pattern = "shell" + " = True"
        if compact_pattern in text or spaced_pattern in text:
            offenders.append(str(path))

    assert offenders == []
