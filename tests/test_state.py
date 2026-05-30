from state import extract_npm_package_from_text, infer_npm_package


def test_extract_npm_package_from_common_module_errors():
    assert extract_npm_package_from_text("Cannot find package 'matrix-js-sdk'") == "matrix-js-sdk"
    assert extract_npm_package_from_text('Cannot find module "@scope/pkg-name"') == "@scope/pkg-name"


def test_extract_npm_package_ignores_relative_and_file_imports():
    assert extract_npm_package_from_text("Cannot find module './local-file.js'") is None
    assert extract_npm_package_from_text("Cannot find package 'file:../local-package'") is None


def test_infer_npm_package_prefers_problem_and_signature():
    state = {
        "user_problem": "OpenClaw reports Cannot find package 'matrix-js-sdk'",
        "signature": {"summary": "ERR_MODULE_NOT_FOUND"},
        "observations": [],
    }

    assert infer_npm_package(state) == "matrix-js-sdk"
