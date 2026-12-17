"""Tool schemas. This is what the AI client sees."""

from mcp.types import Tool

from .client import MAX_PAGE_SIZE, MAX_ROW_LIMIT, VIZ_TYPES


def get_tools() -> list[Tool]:
    return [
        Tool(
            name="list_datasets",
            description="List the datasets (tables) available in Superset, one page at a time.",
            inputSchema={
                "type": "object",
                "properties": {
                    "page": {
                        "type": "integer",
                        "minimum": 0,
                        "default": 0,
                        "description": "Page number, starting at 0",
                    },
                    "page_size": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": MAX_PAGE_SIZE,
                        "default": 20,
                        "description": "Datasets per page",
                    },
                },
            },
        ),
        Tool(
            name="get_dataset",
            description=(
                "Get one dataset by ID, including its columns and metrics. "
                "Call this before create_chart so you know the real column and metric names."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_id": {"type": "integer", "minimum": 1},
                    "include_rendered_sql": {
                        "type": "boolean",
                        "default": True,
                        "description": "Render Jinja macros in the dataset SQL, metrics and columns",
                    },
                },
                "required": ["dataset_id"],
            },
        ),
        Tool(
            name="get_dataset_drill_info",
            description="Get the drill-down information for a dataset.",
            inputSchema={
                "type": "object",
                "properties": {"dataset_id": {"type": "integer", "minimum": 1}},
                "required": ["dataset_id"],
            },
        ),
        Tool(
            name="get_possible_value_for_col",
            description=(
                "Get sample values for a column. Use this to understand categories "
                "before filtering or grouping. Returns at most 100 values."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_id": {"type": "integer", "minimum": 1},
                    "column_name": {"type": "string", "minLength": 1},
                },
                "required": ["dataset_id", "column_name"],
            },
        ),
        Tool(
            name="validate_sql",
            description=(
                "Check whether a single SQL condition is valid for a dataset. "
                "Send one condition only, for example \"region = 'EMEA'\"."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "dataset_id": {"type": "integer", "minimum": 1},
                    "expression": {"type": "string", "minLength": 1},
                    "clause": {
                        "type": "string",
                        "enum": ["WHERE", "HAVING"],
                        "default": "WHERE",
                    },
                },
                "required": ["dataset_id", "expression"],
            },
        ),
        Tool(
            name="create_chart",
            description=(
                "Create a chart in Superset. Pick the viz_type from the question: "
                "'big_number_total' for one KPI, 'pie' for a share of a total, "
                "'dist_bar' to compare categories, 'echarts_timeseries_line' or "
                "'echarts_timeseries_bar' for trends over time, 'table' for a breakdown."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "slice_name": {"type": "string", "minLength": 1},
                    "datasource_id": {"type": "integer", "minimum": 1},
                    "viz_type": {"type": "string", "enum": list(VIZ_TYPES)},
                    "metrics": {
                        "type": "array",
                        "description": (
                            "Saved metric names like 'count', or objects "
                            "{column, aggregate, label}. Aggregates: "
                            "SUM, AVG, COUNT, COUNT_DISTINCT, MIN, MAX."
                        ),
                        "default": ["count"],
                    },
                    "groupby": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Column(s) to group by. Required for pie, dist_bar and table.",
                    },
                    "time_column": {
                        "type": "string",
                        "description": "Datetime column. Required for time series charts.",
                    },
                    "time_range": {"type": "string", "default": "No filter"},
                    "time_grain": {
                        "type": "string",
                        "description": "Time series only, for example P1D, P1W or P1M",
                    },
                    "row_limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": MAX_ROW_LIMIT,
                        "default": 100,
                    },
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
