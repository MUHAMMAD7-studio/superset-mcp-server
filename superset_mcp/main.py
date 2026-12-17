"""Command line entry point."""

import argparse
import asyncio
import contextlib
import logging
import os
import sys

import uvicorn
from mcp.server.stdio import stdio_server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from .auth import BearerAuthMiddleware
from .client import SupersetClient, SupersetError
from .config import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    DEFAULT_TRANSPORT,
    ConfigError,
    load_auth_settings,
    load_superset_settings,
)
from .handlers import ToolHandler
from .server import server, state

logger = logging.getLogger("superset_mcp")


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )


# ---------------------------------------------------------------------------
# stdio transport: used by local desktop clients, no network, no auth
# ---------------------------------------------------------------------------


async def run_stdio() -> None:
    client = SupersetClient(load_superset_settings())
    try:
        await client.authenticate()
        state.handler = ToolHandler(client)
        state.require_auth = False

        logger.info("Starting MCP server on stdio")
        async with stdio_server() as (read_stream, write_stream):
            await server.run(
                read_stream,
                write_stream,
                server.create_initialization_options(),
            )
    finally:
        await client.close()


class _McpApp:
    """ASGI wrapper for the exact /mcp path.

    Mounted apps also answer /mcp/, but a request to /mcp itself gets a 307
    redirect from Starlette. Some MCP clients do not follow redirects, so the
    exact path is routed here as well.
    """

    def __init__(self, manager: StreamableHTTPSessionManager):
        self._manager = manager

    async def __call__(self, scope, receive, send) -> None:
        await self._manager.handle_request(scope, receive, send)


# ---------------------------------------------------------------------------
# streamable-http transport: used for remote and Kubernetes deployments
# ---------------------------------------------------------------------------


async def _login_until_success(client: SupersetClient) -> None:
    """Keep trying to log in so a Superset restart does not crash the pod."""
    delay = 1.0
    while True:
        try:
            await client.authenticate()
            return
        except SupersetError as exc:
            logger.warning("Superset login failed (%s), retrying in %.0fs", exc, delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60.0)


def build_http_app() -> Starlette:
    client = SupersetClient(load_superset_settings())
    auth = load_auth_settings()

    state.handler = ToolHandler(client)
    state.require_auth = auth.enabled

    if not auth.enabled:
        logger.warning(
            "MCP_AUTH_TOKEN is not set, so /mcp is open to anyone. "
            "This is only acceptable for local development."
        )

    session_manager = StreamableHTTPSessionManager(app=server, stateless=True)

    async def healthz(request: Request) -> JSONResponse:
        """Liveness: the process is up. Must not depend on Superset."""
        return JSONResponse({"status": "ok"})

    async def readyz(request: Request) -> JSONResponse:
        """Readiness: we can actually talk to Superset."""
        if client.is_authenticated:
            return JSONResponse({"status": "ready"})
        return JSONResponse({"status": "not ready"}, status_code=503)

    @contextlib.asynccontextmanager
    async def lifespan(app: Starlette):
        login_task = asyncio.create_task(_login_until_success(client))
        try:
            async with session_manager.run():
                logger.info("Starting MCP server on streamable-http")
                yield
        finally:
            login_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await login_task
            await client.close()

    middleware = []
    if auth.enabled:
        middleware.append(Middleware(BearerAuthMiddleware, token=auth.token))

    return Starlette(
        routes=[
            Route("/healthz", healthz),
            Route("/readyz", readyz),
            Route("/mcp", endpoint=_McpApp(session_manager)),
            Mount("/mcp", app=session_manager.handle_request),
        ],
        middleware=middleware,
        lifespan=lifespan,
    )


def run_http(host: str, port: int) -> None:
    uvicorn.run(
        build_http_app(),
        host=host,
        port=port,
        log_level="info",
        proxy_headers=True,
        forwarded_allow_ips="*",
        timeout_graceful_shutdown=10,
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="superset-mcp",
        description="MCP server that exposes Apache Superset to AI assistants.",
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        default=os.environ.get("MCP_TRANSPORT", DEFAULT_TRANSPORT),
        help="Transport to serve on. Defaults to $MCP_TRANSPORT or streamable-http.",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("MCP_HOST", DEFAULT_HOST),
        help="HTTP bind address. Defaults to $MCP_HOST or 0.0.0.0.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("MCP_PORT", DEFAULT_PORT)),
        help="HTTP port. Defaults to $MCP_PORT or 5008.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    args = parse_args(argv)

    try:
        if args.transport == "stdio":
            asyncio.run(run_stdio())
        else:
            run_http(args.host, args.port)
    except ConfigError as exc:
        logger.error("%s", exc)
        return 1
    except KeyboardInterrupt:
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
