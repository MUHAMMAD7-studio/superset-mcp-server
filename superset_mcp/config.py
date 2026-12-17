"""Settings read from environment variables.

The .env file is loaded here, when the module is imported, so that every
other module (including the CLI argument defaults) sees the same values.
"""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()

DEFAULT_TRANSPORT = "streamable-http"
DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 5008

# Short tokens are easy to guess, so we refuse to start with one.
MIN_AUTH_TOKEN_LENGTH = 32


class ConfigError(RuntimeError):
    """The environment is not usable and the server should not start."""


@dataclass(frozen=True)
class SupersetSettings:
    base_url: str
    username: str
    password: str


@dataclass(frozen=True)
class AuthSettings:
    token: str | None

    @property
    def enabled(self) -> bool:
        return self.token is not None


def load_superset_settings() -> SupersetSettings:
    required = ("SUPERSET_BASE_URL", "SUPERSET_USERNAME", "SUPERSET_PASSWORD")
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        raise ConfigError("Missing required environment variables: " + ", ".join(missing))

    return SupersetSettings(
        base_url=os.environ["SUPERSET_BASE_URL"].rstrip("/"),
        username=os.environ["SUPERSET_USERNAME"],
        password=os.environ["SUPERSET_PASSWORD"],
    )


def load_auth_settings() -> AuthSettings:
    """Read the bearer token used to protect the HTTP transport.

    Fails closed: without a token the server refuses to start, unless
    MCP_ALLOW_UNAUTHENTICATED=true is set for local development.
    """
    token = os.environ.get("MCP_AUTH_TOKEN", "").strip()
    allow_unauthenticated = os.environ.get("MCP_ALLOW_UNAUTHENTICATED", "").lower() in {
        "1",
        "true",
        "yes",
    }

    if token and len(token) < MIN_AUTH_TOKEN_LENGTH:
        raise ConfigError(
            f"MCP_AUTH_TOKEN must be at least {MIN_AUTH_TOKEN_LENGTH} characters. "
            "Generate one with: openssl rand -hex 32"
        )

    if not token and not allow_unauthenticated:
        raise ConfigError(
            "MCP_AUTH_TOKEN is not set, so the HTTP transport would be open to anyone. "
            "Set a token, or set MCP_ALLOW_UNAUTHENTICATED=true for local development only."
        )

    return AuthSettings(token=token or None)
