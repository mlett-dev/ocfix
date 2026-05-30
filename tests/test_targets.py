from probes.registry import PROBES
from targets import all_target_summaries, get_target, probe_catalog_for_target, target_names
from cli import build_initial_state


def test_target_model_lists_expected_targets():
    assert target_names() == ["anytype", "matrix", "nextcloud", "ollama", "openclaw"]


def test_target_summaries_include_docs_and_issue_providers():
    summaries = all_target_summaries()

    assert summaries["openclaw"]["docs_provider"]["github_repos"] == ("openclaw/openclaw",)
    assert "https://docs.nextcloud.com/server/latest/admin_manual/" in summaries["nextcloud"]["docs_provider"]["docs_urls"]
    assert "ollama/ollama" in summaries["ollama"]["docs_provider"]["github_repos"]
    assert "matrix-org/dendrite" in summaries["matrix"]["docs_provider"]["github_repos"]
    assert "anyproto/any-sync-node" in summaries["anytype"]["docs_provider"]["github_repos"]


def test_openclaw_target_includes_existing_probe_pack():
    catalog = probe_catalog_for_target("openclaw", PROBES)

    assert "versions" in catalog
    assert "package_dependency_check" in catalog
    assert "openclaw_github_releases" in catalog


def test_ollama_target_includes_ollama_probe_pack():
    target = get_target("ollama")
    catalog = probe_catalog_for_target("ollama", PROBES)

    assert target.rule_pack.categories == ("ollama-model", "ollama-service")
    assert "ollama_versions" in catalog
    assert "ollama_status" in catalog
    assert "ollama_tags" in catalog
    assert "ollama_model_check" in catalog
    assert "openclaw_github_releases" not in catalog


def test_nextcloud_matrix_anytype_targets_include_basis_probe_packs():
    assert {"nextcloud_occ_status", "nextcloud_config", "nextcloud_logs", "rules"}.issubset(
        probe_catalog_for_target("nextcloud", PROBES)
    )
    assert {"matrix_service_status", "matrix_config", "matrix_logs", "rules"}.issubset(
        probe_catalog_for_target("matrix", PROBES)
    )
    assert {"anytype_processes", "anytype_configs", "anytype_logs", "rules"}.issubset(
        probe_catalog_for_target("anytype", PROBES)
    )


def test_build_initial_state_records_selected_target():
    state = build_initial_state(
        "Ollama model missing",
        max_rounds=0,
        thread_id="target-state",
        profiles=None,
        state_dirs=None,
        web=False,
        rag=False,
        rag_auto_index=False,
        target="ollama",
        use_env_defaults=False,
    )

    assert state["target"] == "ollama"
    assert state["web_mode"] == "live"
