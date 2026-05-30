from probes.selfhosted import probe_anytype_configs, probe_matrix_config, probe_nextcloud_config


def test_nextcloud_config_probe_reads_only_scan_roots_and_redacts(tmp_path):
    root = tmp_path / "nextcloud"
    blocked = tmp_path / "blocked"
    (root / "config").mkdir(parents=True)
    blocked.mkdir()
    (root / "config/config.php").write_text("<?php $CONFIG = ['password' => 'secret-value'];", encoding="utf-8")
    (blocked / "config.php").write_text("password=blocked-secret", encoding="utf-8")

    result = probe_nextcloud_config({"scan_roots": [str(root)]})

    assert len(result["files"]) == 1
    assert result["files"][0]["path"].endswith("config.php")
    assert "secret-value" not in result["files"][0]["content"]
    assert "blocked-secret" not in result["files"][0]["content"]


def test_matrix_config_probe_reads_homeserver_yaml(tmp_path):
    root = tmp_path / "matrix"
    root.mkdir()
    (root / "homeserver.yaml").write_text("server_name: example.invalid\nmacaroon_secret_key: secret", encoding="utf-8")

    result = probe_matrix_config({"scan_roots": [str(root)]})

    assert len(result["files"]) == 1
    assert "macaroon_secret_key=<REDACTED>" in result["files"][0]["content"]


def test_anytype_configs_probe_reads_compose_candidate(tmp_path):
    root = tmp_path / "anytype"
    root.mkdir()
    (root / "docker-compose.yml").write_text("services:\n  any-sync:\n    image: anytype\n", encoding="utf-8")

    result = probe_anytype_configs({"scan_roots": [str(root)]})

    assert len(result["files"]) == 1
    assert "any-sync" in result["files"][0]["content"]
