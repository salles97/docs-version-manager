from pydantic import SecretStr

from doc_version_manager.config import Settings, normalize_github_private_key


def test_normalize_github_private_key_converts_escaped_newlines() -> None:
    raw = "-----BEGIN RSA PRIVATE KEY-----\\nABC\\n-----END RSA PRIVATE KEY-----"
    normalized = normalize_github_private_key(raw)
    assert normalized == "-----BEGIN RSA PRIVATE KEY-----\nABC\n-----END RSA PRIVATE KEY-----"


def test_settings_normalizes_private_key_from_env_style_string() -> None:
    settings = Settings(
        github_private_key=(
            '"-----BEGIN RSA PRIVATE KEY-----\\nABC\\n-----END RSA PRIVATE KEY-----"'
        )
    )
    assert (
        settings.github_private_key.get_secret_value()
        == "-----BEGIN RSA PRIVATE KEY-----\nABC\n-----END RSA PRIVATE KEY-----"
    )


def test_settings_expose_api_key_and_repository() -> None:
    settings = Settings(
        api_key="secret-key",
        github_org="acme",
        github_repository="docs",
    )
    assert settings.api_key == SecretStr("secret-key")
    assert settings.github_repository == "docs"
    assert "xlsx" in settings.allowed_extensions
