from mcp.types import Tool

def get_tools() -> list[Tool]:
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