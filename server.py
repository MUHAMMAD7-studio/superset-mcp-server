import os
import sys
import json
import argparse
import asyncio
import contextlib
import logging
from typing import Optional

from dotenv import load_dotenv
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from starlette.types import ASGIApp
import uvicorn

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import Tool, TextContent

from SupersetClient import SupersetClient, SupersetConfig
#   Loading -env before importing auth module
load_dotenv()
from auth import (
    MCPAuthMiddleware,
    AuthConfig,
    AuthError,
    require_auth,
    is_authenticated,
    ToolGate,
    current_token,
    current_transport
)

# Logging — stderr only. stdout must stay reserved for JSON-RPC when running
# in stdio mode, and stderr is also what container log collectors pick up.
logging.basicConfig(level=logging.INFO, stream=sys.stderr)
logger = logging.getLogger(__name__)

# Create the MCP server (transport-agnostic — same Server instance is reused
# for stdio and streamable-http)
server = Server("superset-mcp")

# Global client instance, initialized in `lifespan`/`main`
client: Optional[SupersetClient] = None


@server.list_tools()
async def list_tools() -> list[Tool]:
    """
    Tells the AI which tools are available.
    Each Tool has name, description, inputSchema (json schema)
    """
    return [
        Tool(
            name="list_datasets",
            description="List all datasets (tables) available in Superset with pagination",
            inputSchema={
                "type": "object",
                "properties": {
                    "page": {"type": "integer", "default": 0, "description": "Page number (0-indexed)"},
                    "page_size": {"type": "integer", "default": 20, "description": "Items per page"},
                },
            },
        ),
        Tool(
            name="get_dataset",
            description="Get a dataset (table) by ID, optionally with Jinja macros in sql, metrics and columns rendered",
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_id": {"type": "integer", "description": "ID for the dataset"},
                    "include_rendered_sql": {"type": "boolean", "default": True, "description": "Render Jinja macros in sql, metrics and columns"},
                },
                "required": ["dataset_id"],
            },
        ),
        Tool(
            name="get_dataset_drill_info",
            description="Get a dataset (table) drill info by ID",
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_id": {"type": "integer", "description": "ID for the dataset"},
                },
                "required": ["dataset_id"],
            },
        ),
        Tool(
            name="get_possible_value_for_col",
            description="Get possible values for a datasource column to understand the data",
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_id": {"type": "integer", "description": "ID for the dataset"},
                    "column_name": {"type": "string", "description": "The name of the column to get values for"},
                },
                "required": ["dataset_id", "column_name"],
            },
        ),
        Tool(
            name="validate_sql",
            description="Validate a SQL expression against a datasource",
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_id": {"type": "integer", "description": "ID for the dataset"},
                    "clause": {"type": "string", "description": "SQL clause type for filter expressions", "enum": ["WHERE", "HAVING"], "default": "WHERE"},
                    "expression": {"type": "string", "description": "The SQL expression to validate"},
                    "expression_type": {"type": "string", "description": "The type of SQL expression", "enum": ["column", "metric", "where", "having"], "default": "where"},
                },
                "required": ["dataset_id", "expression"],
            },
        ),
        Tool(
            name="create_chart",
            description=(
                "Create a chart in Superset. Choose a viz_type based on the question: "
                "'big_number_total' for a single KPI, 'pie' for share/proportion of a category, "
                "'dist_bar' for comparing categories, 'echarts_timeseries_line' or "
                "'echarts_timeseries_bar' for trends over time (requires time_column), "
                "'table' for a detailed breakdown. Use get_dataset first to see available "
                "column and metric names for the dataset."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "slice_name": {"type": "string", "description": "Chart title"},
                    "datasource_id": {"type": "integer", "description": "Dataset ID from list_datasets"},
                    "viz_type": {
                        "type": "string",
                        "enum": ["big_number_total", "pie", "dist_bar",
                                 "echarts_timeseries_line", "echarts_timeseries_bar", "table"],
                    },
                    "metrics": {
                        "type": "array",
                        "description": (
                            "List of metrics. Either a saved metric name string (e.g. 'count'), "
                            "or an object {column, aggregate, label}."
                        ),
                        "items": {},
                        "default": ["count"],
                    },
                    "groupby": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Dimension column(s) to group by. Required for pie/dist_bar/table.",
                    },
                    "time_column": {
                        "type": "string",
                        "description": "Datetime column, required for time series viz_types",
                    },
                    "time_range": {"type": "string", "default": "No filter"},
                    "time_grain": {
                        "type": "string",
                        "description": "e.g. P1D (day), P1W (week), P1M (month) — time series only",
                    },
                    "row_limit": {"type": "integer", "default": 100},
                    "filters": {
                        "type": "array",
                        "description": "List of {column, operator, value}",
                        "items": {
                            "type": "object",
                            "properties": {
                                "column": {"type": "string"},
                                "operator": {"type": "string"},
                                "value": {},
                            },
                            "required": ["column", "operator"],
                        },
                    },
                    "order_desc": {"type": "boolean", "default": True},
                    "description": {"type": "string"},
                },
                "required": ["slice_name", "datasource_id", "viz_type"],
            },
        ),
    ]


@server.call_tool()
async def call_tool(name: str, arguments: Optional[dict] = None) -> list[TextContent]:
    """
    Execute a tool. The AI calls this when it wants to use a tool.
    name = tool name (e.g., "list_datasets")
    arguments = dict of args (e.g., {"page": 0, "page_size": 10})

    Must return a list of Content objects (TextContent, ImageContent, etc.)
    """
    global client

    try:
        validated_token = require_auth()
    except AuthError as e:
        return [TextContent(type="text", text=f"Auth error: {e.message}")]
    
    if client is None:
        raise RuntimeError("Superset client not initialized")

    args = arguments or {}
    result = {}

    try:
        if name == "list_datasets":
            logger.info(f"Argurments {args.get("page")} {args.get("page_size")}")
            result = await client.list_datasets(
                page=args.get("page", 0),
                page_size=args.get("page_size", 20),
            )
        elif name == "get_dataset":
            result = await client.get_dataset(
                dataset_id=args.get("dataset_id"),
                include_rendered_sql=args.get("include_rendered_sql", True),
            )
        elif name == "get_dataset_drill_info":
            result = await client.get_dataset_drill_info(
                dataset_id=args.get("dataset_id"),
            )
        elif name == "get_possible_value_for_col":
            result = await client.get_possible_value_for_col(
                dataset_id=args.get("dataset_id"),
                column_name=args.get("column_name"),
            )
        elif name == "validate_sql":
            result = await client.validate_sql(
                dataset_id=args.get("dataset_id"),
                expression=args.get("expression"),
                clause=args.get("clause", "WHERE"),
                expression_type=args.get("expression_type", "where"),
            )
        elif name == "create_chart":
            logger.info(f"User {validated_token[:8]}... creating chart")
            result = await client.create_chart(
                slice_name=args.get("slice_name"),
                datasource_id=args.get("datasource_id"),
                viz_type=args.get("viz_type"),
                metrics=args.get("metrics"),
                groupby=args.get("groupby"),
                time_column=args.get("time_column"),
                time_range=args.get("time_range", "No filter"),
                time_grain=args.get("time_grain"),
                row_limit=args.get("row_limit", 100),
                filters=args.get("filters"),
                order_desc=args.get("order_desc", True),
                description=args.get("description"),
            )
        else:
            raise ValueError(f"Unknown tool: {name}")
    except Exception as e:
        logger.exception(f"Tool '{name}' failed")
        return [TextContent(type="text", text=json.dumps({"error": str(e)}))]

    return [TextContent(type="text", text=json.dumps(result, indent=2, default=str))]


def _load_config() -> SupersetConfig:
    return SupersetConfig(
        base_url=os.environ["SUPERSET_BASE_URL"],
        username=os.environ["SUPERSET_USERNAME"],
        password=os.environ["SUPERSET_PASSWORD"],
    )


async def _init_client() -> SupersetClient:
    global client
    client = SupersetClient(_load_config())
    if not await client.authenticate():
        raise RuntimeError("Superset authentication failed")
    return client


# stdio entrypoint — local dev
async def run_stdio():
    load_dotenv()
    current_transport.set("stdio")
    await _init_client()
    logger.info("Starting MCP server (stdio transport)...")
    try:
        async with stdio_server() as (read_stream, write_stream):
            await server.run(
                read_stream,
                write_stream,
                server.create_initialization_options(),
            )
    finally:
        if client:
            await client.close()


class BearerAuthMiddleware(BaseHTTPMiddleware):
    """
    Minimal bearer-token check for the /mcp endpoint.

    A remote MCP server sitting behind a public Ingress is reachable by
    anyone who has the URL, and its tools call out to Superset on the
    caller's behalf — so it needs *some* gate even before you layer on
    full OAuth2 (which the MCP spec expects for production remote servers).
    Set MCP_AUTH_TOKEN to enable; leave unset only for local/dev use.
    """

    def __init__(self, app: ASGIApp, token: Optional[str]):
        super().__init__(app)
        self.token = token

    async def dispatch(self, request: Request, call_next):
        if self.token and request.url.path.startswith("/mcp"):
            header = request.headers.get("authorization", "")
            if header != f"Bearer {self.token}":
                return JSONResponse({"error": "unauthorized"}, status_code=401)
        return await call_next(request)


# ---------------------------------------------------------------------------
# streamable-http entrypoint — remote / Kubernetes deployment
# ---------------------------------------------------------------------------
def build_http_app() -> Starlette:
    session_manager = StreamableHTTPSessionManager(app=server, stateless=True)

    async def healthz(request: Request) -> JSONResponse:
        ok = client is not None and client.config.access_token is not None
        return JSONResponse(
            {"status": "ok" if ok else "not ready"},
            status_code=200 if ok else 503,
        )

    @contextlib.asynccontextmanager
    async def lifespan(app: Starlette):
        # Warn if auth is disabled in production
        current_transport.set("http")
        auth_cfg = AuthConfig.from_env()
        if not auth_cfg.enabled:
            logger.warning(
                "MCP_AUTH_TOKEN is not set — /mcp is UNPROTECTED. "
                "Set MCP_AUTH_TOKEN before exposing this server publicly."
            )

        await _init_client()
        async with session_manager.run():
            logger.info("Starting MCP server (streamable-http transport)...")
            yield
        if client:
            await client.close()

    return Starlette(
        routes=[
            Route("/healthz", healthz),
            Mount("/mcp", app=session_manager.handle_request),
        ],
        middleware=[
            Middleware(MCPAuthMiddleware),   # ← NEW: reads MCP_AUTH_TOKEN from env
        ],
        lifespan=lifespan,
    )

def run_http(host: str, port: int):
    app = build_http_app()
    uvicorn.run(app, host=host, port=port, log_level="info")


def main():
    

    parser = argparse.ArgumentParser(description="Superset MCP server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        default=os.environ.get("MCP_TRANSPORT", "streamable-http"),
        help="Transport to serve on (default: streamable-http, or $MCP_TRANSPORT)",
    )
    parser.add_argument("--host", default=os.environ.get("MCP_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("MCP_PORT", "5008")))
    args = parser.parse_args()

    
    if args.transport == "stdio":
        logger.info(f"Running on {os.environ.get("MCP_TRANSPORT", "streamable-http")} Transport")
        asyncio.run(run_stdio())
    else:
        logger.info(f"Running on {os.environ.get("MCP_TRANSPORT", "streamable-http")} Transport")
        run_http(args.host, args.port)


if __name__ == "__main__":
    main()
    #asyncio.run(run_stdio())