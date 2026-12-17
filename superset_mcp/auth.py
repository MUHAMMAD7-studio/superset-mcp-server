"""Bearer token check for the HTTP transport."""

import contextvars
import hmac
from typing import Optional

from starlette.datastructures import Headers
from starlette.responses import JSONResponse

# The MCP tool handler never receives the Starlette request, so the token that
# authenticated the current request is passed through a context variable.
_current_token: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "current_token", default=None
)


def current_token() -> Optional[str]:
    """Token that authenticated the request currently being handled."""
    return _current_token.get()


def _extract_bearer(header: str) -> Optional[str]:
    parts = header.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return parts[1].strip() or None


class BearerAuthMiddleware:
    """Rejects requests to /mcp that do not carry the configured token.

    This is plain ASGI middleware instead of Starlette's BaseHTTPMiddleware.
    BaseHTTPMiddleware runs the endpoint in a separate task, and context
    variables set in the middleware do not reliably reach it. Here the
    downstream app is awaited in the same task, so current_token() works
    inside the tool handler.
    """

    def __init__(self, app, token: str):
        self.app = app
        self._token = token.encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/mcp"):
            await self.app(scope, receive, send)
            return

        header = Headers(scope=scope).get("authorization", "")
        presented = _extract_bearer(header)
        if presented is None or not hmac.compare_digest(presented.encode(), self._token):
            response = JSONResponse(
                {"error": "unauthorized"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return

        reset = _current_token.set(presented)
        try:
            await self.app(scope, receive, send)
        finally:
            _current_token.reset(reset)
