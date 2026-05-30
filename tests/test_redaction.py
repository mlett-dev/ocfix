from common import cap, redact


def test_redact_masks_common_secret_assignments():
    text = "token=abc123 password:super-secret api_key=key-value normal=value"

    redacted = redact(text)

    assert "abc123" not in redacted
    assert "super-secret" not in redacted
    assert "key-value" not in redacted
    assert "token=<REDACTED>" in redacted
    assert "password=<REDACTED>" in redacted
    assert "api_key=<REDACTED>" in redacted
    assert "normal=value" in redacted


def test_redact_masks_json_yaml_urls_bearer_and_private_keys():
    text = """
{
  "api_key": "json-secret",
  "password": "json-password"
}
database_url: postgresql://db_user:db-pass@example.invalid/app
Authorization: Bearer eyJhbGciOiJIUzI1Ni.secret
-----BEGIN PRIVATE KEY-----
abc123
-----END PRIVATE KEY-----
"""

    redacted = redact(text)

    assert "json-secret" not in redacted
    assert "json-password" not in redacted
    assert "db_user" not in redacted
    assert "db-pass" not in redacted
    assert "eyJhbGciOiJIUzI1Ni.secret" not in redacted
    assert "abc123" not in redacted
    assert '"api_key"=<REDACTED>' in redacted
    assert "postgresql://<REDACTED>@example.invalid/app" in redacted
    assert "Bearer <REDACTED>" in redacted
    assert "<REDACTED_PRIVATE_KEY>" in redacted


def test_cap_redacts_before_truncating():
    capped = cap("token=abc123 " + "x" * 100, limit=30)

    assert "abc123" not in capped
    assert "<REDACTED>" in capped
    assert "truncated" in capped
