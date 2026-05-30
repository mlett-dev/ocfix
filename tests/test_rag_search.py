from rag.search import build_keyword_terms, keyword_score_text, tokenize_for_keyword_search


def test_tokenize_for_keyword_search_keeps_diagnostic_symbols():
    tokens = tokenize_for_keyword_search(
        "ERR_MODULE_NOT_FOUND in /home/user/.openclaw/config.json for matrix-js-sdk"
    )

    assert "err_module_not_found" in tokens
    assert "/home/user/.openclaw/config.json" in tokens
    assert "matrix-js-sdk" in tokens


def test_build_keyword_terms_extracts_exact_and_high_value_terms():
    terms = build_keyword_terms(
        "OpenClaw cannot find package 'matrix-js-sdk' after openclaw@1.2.3 reads package.json"
    )

    assert "matrix-js-sdk" in terms["exact_phrases"]
    assert "openclaw@1.2.3" in terms["high_value_terms"]
    assert "package.json" in terms["high_value_terms"]


def test_keyword_score_text_prioritizes_specific_diagnostic_matches():
    terms = build_keyword_terms("OpenClaw cannot find package 'matrix-js-sdk' package.json")

    specific = keyword_score_text(
        "OpenClaw startup failed: Cannot find package 'matrix-js-sdk' while reading package.json",
        terms,
    )
    generic = keyword_score_text(
        "OpenClaw package configuration cannot find a generic optional dependency",
        terms,
    )

    assert specific["raw"] > generic["raw"]
    assert "matrix-js-sdk" in specific["matched_phrases"]
    assert "package.json" in specific["matched_high_value"]
