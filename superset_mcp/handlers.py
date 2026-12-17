"""Executes tool calls by delegating to the Superset client."""

import json
import logging
from typing import Any, Optional

from mcp.types import TextContent

from .client import SupersetClient, SupersetError

logger = logging.getLogger(__name__)


def _error(message: str) -> list[TextContent]:
    return [TextContent(type="text", text=json.dumps({"error": message}))]


class ToolHandler:
    def __init__(self, client: SupersetClient):
        self._client = client
        self._tools = {
            "list_datasets": self._list_datasets,
            "get_dataset": self._get_dataset,
            "get_dataset_drill_info": self._get_dataset_drill_info,
            "get_possible_value_for_col": self._get_possible_value_for_col,
            "validate_sql": self._validate_sql,
            "create_chart": self._create_chart,
        }

    async def execute(self, name: str, arguments: Optional[dict] = None) -> list[TextContent]:
        tool = self._tools.get(name)
        if tool is None:
            return _error(f"Unknown tool: {name}")

        try:
            result = await tool(arguments or {})
        except (SupersetError, ValueError) as exc:
            # Expected problems: show them to the client, keep the details in the log.
            logger.warning("Tool %s failed: %s", name, exc)
            return _error(str(exc))
        except Exception:
            logger.exception("Tool %s crashed", name)
            return _error("The server could not complete the request")

        return [TextContent(type="text", text=json.dumps(result, indent=2, default=str))]

    async def _list_datasets(self, args: dict) -> Any:
        return await self._client.list_datasets(
            page=args.get("page", 0),
            page_size=args.get("page_size", 20),
        )

    async def _get_dataset(self, args: dict) -> Any:
        return await self._client.get_dataset(
            dataset_id=args.get("dataset_id"),
            include_rendered_sql=args.get("include_rendered_sql", True),
        )

    async def _get_dataset_drill_info(self, args: dict) -> Any:
        return await self._client.get_dataset_drill_info(
            dataset_id=args.get("dataset_id"),
        )

    async def _get_possible_value_for_col(self, args: dict) -> Any:
        return await self._client.get_possible_value_for_col(
            dataset_id=args.get("dataset_id"),
            column_name=args.get("column_name"),
        )

    async def _validate_sql(self, args: dict) -> Any:
        return await self._client.validate_sql(
            dataset_id=args.get("dataset_id"),
            expression=args.get("expression"),
            clause=args.get("clause", "WHERE"),
        )

    async def _create_chart(self, args: dict) -> Any:
        logger.info("[AUDIT] create_chart %r", args.get("slice_name"))
        return await self._client.create_chart(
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
