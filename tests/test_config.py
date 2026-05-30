from config import DEFAULT_ALLOWED_WEB_HOSTS, parse_allowed_web_hosts


def test_parse_allowed_web_hosts_defaults_to_builtin_allowlist():
    assert parse_allowed_web_hosts(None) == DEFAULT_ALLOWED_WEB_HOSTS


def test_parse_allowed_web_hosts_normalizes_csv_values():
    hosts = parse_allowed_web_hosts(" api.github.com, EXAMPLE.invalid ,,registry.npmjs.org ")

    assert hosts == {"api.github.com", "example.invalid", "registry.npmjs.org"}
