"""
auth.py Minimal auth for Superset MCP.

"""
import os
import hmac
import logging
import contextvars
from typing import Optional
from dataclasses import dataclass

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

logger = logging.getLogger(__name__)

# Per-request validated token (isolated across concurrent requests)
current_token: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "current_token", default=None
)


class AuthError(Exception):
    def __init__(self, message: str, status_code: int = 401):
        self.message = message
        self.status_code = status_code
        super().__init__(message)


@dataclass(frozen=True)
class AuthConfig:
    secret: Optional[str]
    enabled: bool

    @classmethod
    def from_env(cls) -> "AuthConfig":
        """Read fresh from environment every time. Import-order safe."""
        secret = os.environ.get("MCP_AUTH_TOKEN")
        # Require at least 8 chars; adjust to your policy (32+ recommended)
        enabled = secret is not None and len(secret.strip()) >= 8
        return cls(secret=secret, enabled=enabled)


# Token parsing & verification

def _extract_bearer(header_value: Optional[str]) -> Optional[str]:
    if not header_value:
        return None
    parts = header_value.strip().split(maxsplit=1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1]
    if len(parts) == 1:
        return parts[0]
    return None


def verify_token(header_value: Optional[str]) -> None:
    """
    Verify the Authorization header against MCP_AUTH_TOKEN.
    On success, stores the token in the request-local contextvar.
    On failure, raises AuthError.
    """
    cfg = AuthConfig.from_env()
    if not cfg.enabled:
        return

    presented = _extract_bearer(header_value)
    if presented is None:
        raise AuthError("Missing or malformed Authorization header", status_code=401)

    if cfg.secret is None or not hmac.compare_digest(presented, cfg.secret):
        raise AuthError("Invalid token", status_code=401)

    current_token.set(presented)


def require_auth() -> str:
    """
    Assert that a valid token was verified by the middleware.
    Returns the token string. Raises AuthError if missing.
    """
    cfg = AuthConfig.from_env()
    if not cfg.enabled:
        return ""

    token = current_token.get()
    if token is None:
        raise AuthError("Unauthorized — no valid token in request context", status_code=401)
    return token


# Starlette middleware (HTTP only)
class MCPAuthMiddleware(BaseHTTPMiddleware):
    """
    Guards /mcp endpoints for HTTP transport.
    stdio transport never hits this middleware.
    """

    async def dispatch(self, request: Request, call_next):
        # Only protect MCP endpoints
        if not request.url.path.startswith("/mcp"):
            return await call_next(request)

        cfg = AuthConfig.from_env()
        if not cfg.enabled:
            return await call_next(request)

        try:
            header = request.headers.get("authorization")
            verify_token(header)
        except AuthError as e:
            logger.warning(f"[AUTH] Rejected {request.url.path}: {e.message}")
            return JSONResponse({"error": e.message}, status_code=e.status_code)

        return await call_next(request)