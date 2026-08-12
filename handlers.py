import json
import logging
from typing import Optional
from mcp.types import TextContent
from SupersetClient import SupersetClient, SupersetConfig

logger = logging.getLogger(__name__)

class ToolHandler:
    """
    Encapsulate the logic for tools executions
    """

    def __init__(self, client: SupersetClient):
        self.client = client

    async def execute(self, name: str, arguments: Optional[dict] = None) -> list[TextContent]:
        if self.client is None:
            raise RuntimeError("Superset Clienct not initialized")

        args = arguments or {}
        results = {}
        try:
            if name == "list_datasets":
                result = await self._list_datasets(args)
            elif name == "get_dataset":
                result = await self._get_dataset(args)
            elif name == "get_dataset_drill_info":
                result = await self._get_dataset_drill_info(args)
            elif name == "get_possible_value_for_col":
                result = await self._get_possible_value_for_col(args)
            elif name == "validate_sql":
                result = await self._validate_sql(args)
            elif name == "create_chart":
                result = await self._create_chart(args)
            else:
                raise ValueError(f"Unknown tool: {name}")
        except Exception as e:
            logger.exception(f"Tool '{name}' failed")
            return [TextContent(type="text", text=json.dumps({"error": str(e)}))]

        return [TextContent(type="text", text=json.dumps(result, indent=2, default=str))]

    # ─── Individual tool implementations ───

    async def _list_datasets(self, args: dict) -> dict:
        return await self.client.list_datasets(
            page=args.get("page", 0),
            page_size=args.get("page_size", 20),
        )

    async def _get_dataset(self, args: dict) -> dict:
        return await self.client.get_dataset(
            dataset_id=args.get("dataset_id"),
            include_rendered_sql=args.get("include_rendered_sql", True),
        )

    async def _get_dataset_drill_info(self, args: dict) -> dict:
        return await self.client.get_dataset_drill_info(
            dataset_id=args.get("dataset_id"),
        )

    async def _get_possible_value_for_col(self, args: dict) -> list:
        return await self.client.get_possible_value_for_col(
            dataset_id=args.get("dataset_id"),
            column_name=args.get("column_name"),
        )

    async def _validate_sql(self, args: dict) -> dict:
        return await self.client.validate_sql(
            dataset_id=args.get("dataset_id"),
            clause=args.get("clause", "WHERE"),
            expression=args.get("expression"),
            expression_type=args.get("expression_type", "where"),
        )

    async def _create_chart(self, args: dict) -> dict:
        logger.info(f"[AUDIT] Creating chart '{args.get("slice_name")}'")
        return await self.client.create_chart(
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