import os
import sys
import json
import httpx
import logging
from typing import Any, Union
from dataclasses import dataclass
from typing import Optional

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    stream=sys.stderr
   )
logger = logging.getLogger(__name__)


@dataclass
class SupersetConfig:
    base_url: str
    username: str
    password: str
    access_token: Optional[str] = None
    refresh_token: Optional[str] = None
    exp: Optional[int] = None


class SupersetClient:
    """
    Handles communication with a Superset instance.
    - Auth
    - Typed methods for each endpoint
    """

    def __init__(self, config: SupersetConfig):
        self.config = config
        self.client = httpx.AsyncClient(
            timeout=30,
            headers={"Content-Type": "application/json"},
        )

    async def authenticate(self) -> bool:
        try:
            resp = await self.client.post(
                f"{self.config.base_url}/api/v1/security/login",
                json={
                    "username": self.config.username,
                    "password": self.config.password,
                    "provider": "db",
                    "refresh": True,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            self.config.access_token = data.get("access_token")
            self.config.refresh_token = data.get("refresh_token")

            if self.config.access_token:
                self.client.headers["Authorization"] = f"Bearer {self.config.access_token}"

            logger.info(f"Authenticated with Superset {self.config.base_url}")
            return True
        except Exception as e:
            logger.warning(f"Auth Failed: {e}")
            return False

    async def _request(self, method: str, path: str, **kwargs) -> dict:
        """Core method for making requests to Superset."""
        url = f"{self.config.base_url}{path}"
        try:
            if self.config.access_token:
                self.client.headers["Authorization"] = f"Bearer {self.config.access_token}"

            logger.info(f"Requesting {method} {url}")

            resp = await self.client.request(method, url, **kwargs)
            if resp.status_code == 401 and self.config.refresh_token:
                await self._refresh_token()
                resp = await self.client.request(method, url, **kwargs)

            resp.raise_for_status()
            return resp.json() if resp.content else {}
        except httpx.HTTPStatusError as e:
            logger.info(f"HTTP {e.response.status_code}: {e.response.text}")
            raise

    async def _refresh_token(self):
        resp = await self.client.post(
            f"{self.config.base_url}/api/v1/security/refresh",
            json={"refresh_token": self.config.refresh_token, },
        )
        resp.raise_for_status()
        data = resp.json()
        self.config.access_token = data.get("access_token")
        if self.config.access_token:
            self.client.headers["Authorization"] = f"Bearer {self.config.access_token}"

    async def list_datasets(self, page: int, page_size: int ) -> dict:
        return await self._request(
            "GET",
            "/api/v1/dataset/",
            params={"page": page, "page_size": page_size},
        )

    async def get_dataset(self, dataset_id: int, include_rendered_sql: bool = True) -> dict:
        return await self._request(
            "GET",
            f"/api/v1/dataset/{dataset_id}",
            params={"include_rendered_sql": include_rendered_sql}
        )

    async def get_dataset_drill_info(self, dataset_id: int) -> dict:
        return await self._request(
            "GET",
            f"/api/v1/dataset/{dataset_id}/drill_info/"
        )

    async def get_possible_value_for_col(self, dataset_id: int, column_name: str) -> list:
        return await self._request(
            "GET",
            f"/api/v1/datasource/table/{dataset_id}/column/{column_name}/values/"
        )

    async def validate_sql(self, dataset_id: int, expression: str, clause: str = "WHERE",
                            expression_type: str = "where") -> dict:
        return await self._request(
            "POST",
            f"/api/v1/datasource/table/{dataset_id}/validate_expression/",
            json={
                "clause": clause,
                "expression": expression,
                "expression_type": expression_type,
            }
        )

    def _build_metric(self, metric: Union[str, dict]) -> Union[str, dict]:
        """
        Normalize a metric into what Superset expects.

        Accepts either:
        - A string: a saved metric name on the dataset (e.g. "count") -> passed through as-is
        - A dict: {"column": "revenue", "aggregate": "SUM", "label": "Total Revenue"}
            -> converted into an ad-hoc metric object
        """
        if isinstance(metric, str):
            return metric

        column = metric["column"]
        aggregate = metric.get("aggregate", "SUM").upper()
        label = metric.get("label") or f"{aggregate}({column})"

        return {
            "expressionType": "SIMPLE",
            "column": {"column_name": column},
            "aggregate": aggregate,
            "label": label,
            "optionName": f"metric_{column}_{aggregate}",
        }

    def _build_filter(self, f: dict) -> dict:
        """
        Normalize a simplified filter into Superset's adhoc_filter format.

        Expects: {"column": "status", "operator": "==", "value": "active"}
        Supported operators: ==, !=, >, <, >=, <=, IN, NOT IN, LIKE, IS NULL, IS NOT NULL
        """
        return {
            "expressionType": "SIMPLE",
            "subject": f["column"],
            "operator": f.get("operator", "=="),
            "comparator": f.get("value"),
            "clause": "WHERE",
            "isExtra": False,
        }

    def _build_params(
            self,
            viz_type: str,
            datasource_id: int,
            metrics: list,
            groupby: list[str],
            time_column: Optional[str],
            time_range: str,
            time_grain: Optional[str],
            row_limit: int,
            filters: list,
            order_desc: bool,
        ) -> dict:
        """Build the viz-type-specific `params` payload."""
        built_metrics = [self._build_metric(m) for m in metrics]
        built_filters = [self._build_filter(f) for f in filters]

        base = {
            "datasource": f"{datasource_id}__table",
            "viz_type": viz_type,
            "adhoc_filters": built_filters,
            "row_limit": row_limit,
        }

        if viz_type == "big_number_total":
            base.update({
                "metric": built_metrics[0] if built_metrics else "count",
                "time_range": time_range,
            })

        elif viz_type == "pie":
            base.update({
                "groupby": groupby,
                "metric": built_metrics[0] if built_metrics else "count",
                "time_range": time_range,
                "show_labels": True,
                "show_legend": True,
                "donut": False,
            })

        elif viz_type == "dist_bar":
            # Categorical bar chart — no time axis required
            base.update({
                "groupby": groupby,
                "metrics": built_metrics,
                "order_desc": order_desc,
                "show_legend": True,
            })

        elif viz_type in ("echarts_timeseries_line", "echarts_timeseries_bar"):
            if not time_column:
                raise ValueError(f"{viz_type} requires a time_column")
            base.update({
                "x_axis": time_column,
                "time_grain_sqla": time_grain or "P1D",
                "time_range": time_range,
                "metrics": built_metrics,
                "groupby": groupby,
                "order_desc": order_desc,
                "x_axis_sort_asc": True,
                "show_legend": True,
                "rich_tooltip": True,
            })

        elif viz_type == "table":
            base.update({
                "query_mode": "aggregate",
                "groupby": groupby,
                "metrics": built_metrics,
                "time_range": time_range,
                "order_desc": order_desc,
                "show_totals": True,
            })

        else:
            raise ValueError(
                f"Unsupported viz_type '{viz_type}'. "
                "Supported: big_number_total, pie, dist_bar, "
                "echarts_timeseries_line, echarts_timeseries_bar, table"
            )

        return base

    async def create_chart(
        self,
        slice_name: str,
        datasource_id: int,
        viz_type: str,
        metrics: Optional[list] = None,
        groupby: Optional[list[str]] = None,
        time_column: Optional[str] = None,
        time_range: str = "No filter",
        time_grain: Optional[str] = None,
        row_limit: int = 100,
        filters: Optional[list] = None,
        order_desc: bool = True,
        description: Optional[str] = None,
    ) -> dict:
        """
        Create a chart in Superset from simple, LLM-friendly inputs.

        Args:
            slice_name: Chart title.
            datasource_id: The dataset ID (from list_datasets/get_dataset).
            viz_type: One of "big_number_total", "pie", "dist_bar",
                      "echarts_timeseries_line", "echarts_timeseries_bar", "table".
            metrics: List of metrics. Each item is either:
                     - a string naming a saved metric (e.g. "count"), or
                     - a dict {"column": "revenue", "aggregate": "SUM", "label": "Total Revenue"}
                     Defaults to ["count"] if omitted.
            groupby: List of column names to group/dimension by.
                     Required for pie, dist_bar, table. Optional for time series.
            time_column: Required for echarts_timeseries_* — the datetime column to plot on X.
            time_range: Superset time-range string, e.g. "Last 30 days", "No filter",
                        "2024-01-01 : 2024-12-31".
            time_grain: For time series only, e.g. "P1D" (day), "P1W" (week), "P1M" (month).
            row_limit: Max rows/categories returned.
            filters: List of {"column": ..., "operator": ..., "value": ...} dicts.
            order_desc: Sort descending by the first metric.
            description: Optional chart description.

        Returns:
            dict with the created chart's id and metadata (Superset's raw response).
        """
        metrics = metrics or ["count"]
        groupby = groupby or []
        filters = filters or []

        if viz_type in ("pie", "dist_bar", "table") and not groupby:
            raise ValueError(f"viz_type '{viz_type}' requires at least one groupby column")

        params = self._build_params(
            viz_type=viz_type,
            datasource_id=datasource_id,
            metrics=metrics,
            groupby=groupby,
            time_column=time_column,
            time_range=time_range,
            time_grain=time_grain,
            row_limit=row_limit,
            filters=filters,
            order_desc=order_desc,
        )

        payload = {
            "slice_name": slice_name,
            "viz_type": viz_type,
            "datasource_id": datasource_id,
            "datasource_type": "table",
            "params": json.dumps(params),
        }
        if description:
            payload["description"] = description

        return await self._request("POST", "/api/v1/chart/", json=payload)

    async def close(self):
        await self.client.aclose()