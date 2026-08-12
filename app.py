"""
app.py Bootstrap, transport, and auth integration.

Auth policy:
  • stdio transport        → NO auth (local process )
  • streamable-http transport → Auth enforced if MCP_AUTH_TOKEN is set

Architecture:
  • tools.py     → schema definitions
  • handlers.py  → execution logic
  • auth.py      → auth verification (HTTP only)
  • app.py       → wiring + transport + lifecycle
"""
import os
import sys
import argparse
import asyncio
import contextlib
import logging
from typing import Optional

from dotenv import load_dotenv

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import Tool, TextContent

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
import uvicorn

from SupersetClient import SupersetClient, SupersetConfig
from tools import get_tools
from handlers import ToolHandler
from auth import MCPAuthMiddleware, AuthConfig, AuthError, require_auth

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Global state
# ---------------------------------------------------------------------------
handler: Optional[ToolHandler] = None
client: Optional[SupersetClient] = None

# Transport-specific auth flag. Set once during startup.
_auth_enabled: bool = False

# ---------------------------------------------------------------------------
# MCP Server (transport-agnostic)
# ---------------------------------------------------------------------------
mcp_server = Server("superset-mcp")


@mcp_server.list_tools()
async def list_tools() -> list[Tool]:
    """Delegate to tools.py — pure schema definitions."""
    return get_tools()


@mcp_server.call_tool()
async def call_tool(name: str, arguments: Optional[dict] = None) -> list[TextContent]:
    """
    Route tool calls to handlers.py.

    Auth gate: only enforced for HTTP transport.
    stdio transport skips auth entirely.
    """
    global _auth_enabled, handler

    # ─── Auth gate (HTTP only) ───
    if _auth_enabled:
        try:
            require_auth()
        except AuthError as e:
            return [TextContent(type="text", text=f"Auth error: {e.message}")]

    # ─── Handler gate ───
    if handler is None:
        raise RuntimeError(
            "ToolHandler is not initialized. "
            "This usually means Superset authentication failed during startup. "
            "Check server logs above for the original error."
        )

    return await handler.execute(name, arguments)


# ---------------------------------------------------------------------------
# Superset client / handler lifecycle
# ---------------------------------------------------------------------------

def _load_config() -> SupersetConfig:
    """Read Superset credentials from environment."""
    required = ["SUPERSET_BASE_URL", "SUPERSET_USERNAME", "SUPERSET_PASSWORD"]
    missing = [k for k in required if not os.environ.get(k)]
    if missing:
        raise RuntimeError(f"Missing required env vars: {missing}")
    return SupersetConfig(
        base_url=os.environ["SUPERSET_BASE_URL"],
        username=os.environ["SUPERSET_USERNAME"],
        password=os.environ["SUPERSET_PASSWORD"],
    )


async def _init_handler() -> ToolHandler:
    """
    Authenticate with Superset and create the ToolHandler.
    This BLOCKS until complete — no requests are accepted until it returns.
    """
    global handler, client
    cfg = _load_config()
    client = SupersetClient(cfg)
    if not await client.authenticate():
        raise RuntimeError("Superset authentication failed — check credentials")
    handler = ToolHandler(client)
    logger.info("✅ Superset client and ToolHandler initialized")
    return handler


async def _shutdown():
    """Clean up connections."""
    global handler, client
    if client:
        await client.close()
    handler = None
    logger.info("Superset client closed")


# ---------------------------------------------------------------------------
# stdio Transport — NO AUTH
# ---------------------------------------------------------------------------

async def run_stdio():
    """Run MCP over stdin/stdout. Auth is completely disabled."""
    global _auth_enabled
    _auth_enabled = False

    load_dotenv()
    await _init_handler()  # ← blocks here before server starts

    logger.info("🚀 Starting MCP server (stdio transport) — auth disabled")
    try:
        async with stdio_server() as (read_stream, write_stream):
            await mcp_server.run(
                read_stream,
                write_stream,
                mcp_server.create_initialization_options(),
            )
    finally:
        await _shutdown()


# ---------------------------------------------------------------------------
# streamable-http Transport — AUTH ENFORCED
# ---------------------------------------------------------------------------

def build_http_app() -> Starlette:
    """Build the Starlette app with auth middleware and MCP session manager."""
    load_dotenv()
    session_manager = StreamableHTTPSessionManager(app=mcp_server, stateless=True)

    async def healthz(request: Request) -> JSONResponse:
        ok = client is not None and client.config.access_token is not None
        return JSONResponse(
            {"status": "ok" if ok else "not ready"},
            status_code=200 if ok else 503,
        )

    @contextlib.asynccontextmanager
    async def lifespan(app: Starlette):
        """
        Startup sequence:
        1. Check auth config
        2. Initialize Superset client (BLOCKS until done)
        3. Start MCP session manager
        """
        global _auth_enabled

        cfg = AuthConfig.from_env()
        _auth_enabled = cfg.enabled

        if _auth_enabled:
            logger.info("[AUTH] HTTP auth enabled — /mcp endpoints protected")
        else:
            logger.warning(
                "[AUTH] MCP_AUTH_TOKEN is not set — /mcp is UNPROTECTED. "
                "Set MCP_AUTH_TOKEN before exposing this server publicly."
            )

        # CRITICAL: init handler BEFORE starting session manager
        # so no request can arrive before handler is ready
        await _init_handler()

        async with session_manager.run():
            logger.info("🚀 Starting MCP server (streamable-http transport)")
            yield

        await _shutdown()

    return Starlette(
        routes=[
            Route("/healthz", healthz),
            Mount("/mcp", app=session_manager.handle_request),
        ],
        middleware=[Middleware(MCPAuthMiddleware)],
        lifespan=lifespan,
    )


def run_http(host: str, port: int):
    app = build_http_app()
    uvicorn.run(app, host=host, port=port, log_level="info")


# ---------------------------------------------------------------------------
# Main entrypoint
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Superset MCP Server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        default=os.environ.get("MCP_TRANSPORT", "streamable-http"),
        help="Transport: stdio (local, no auth) or streamable-http (remote, auth)",
    )
    parser.add_argument("--host", default=os.environ.get("MCP_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("MCP_PORT", "5008")))
    args = parser.parse_args()

    if args.transport == "stdio":
        asyncio.run(run_stdio())
    else:
        run_http(args.host, args.port)


if __name__ == "__main__":
    main()