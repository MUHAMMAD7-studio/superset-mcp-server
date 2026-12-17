import pytest

from superset_mcp.config import ConfigError, load_auth_settings


def test_missing_token_refuses_to_start(monkeypatch):
    monkeypatch.delenv("MCP_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("MCP_ALLOW_UNAUTHENTICATED", raising=False)

    with pytest.raises(ConfigError):
        load_auth_settings()


def test_short_token_is_rejected(monkeypatch):
    monkeypatch.setenv("MCP_AUTH_TOKEN", "too-short")

    with pytest.raises(ConfigError):
        load_auth_settings()


def test_token_is_stripped(monkeypatch):
    raw = "a" * 40
    monkeypatch.setenv("MCP_AUTH_TOKEN", f"  {raw}\n")

    settings = load_auth_settings()

    assert settings.enabled
    assert settings.token == raw


def test_unauthenticated_mode_needs_explicit_opt_in(monkeypatch):
    monkeypatch.delenv("MCP_AUTH_TOKEN", raising=False)
    monkeypatch.setenv("MCP_ALLOW_UNAUTHENTICATED", "true")

    settings = load_auth_settings()

    assert not settings.enabled
    assert settings.token is None
