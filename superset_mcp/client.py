"""Async HTTP client for the Superset REST API.

All limits live here as module constants so the tool schemas, the handlers and
the client itself cannot drift apart.
"""

import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import quote

import httpx

from .validation import check_expression

logger = logging.getLogger(__name__)

MAX_PAGE_SIZE = 100
MAX_ROW_LIMIT = 10_000
MAX_DISTINCT_VALUES = 100

ALLOWED_AGGREGATES = {"SUM", "AVG", "COUNT", "COUNT_DISTINCT", "MIN", "MAX"}
ALLOWED_OPERATORS = {
    "==",
    "!=",
    ">",
    "<",
    ">=",
    "<=",
    "IN",
    "NOT IN",
    "LIKE",
    "IS NULL",
    "IS NOT NULL",
}

VIZ_TYPES = (
    "big_number_total",
    "pie",
    "dist_bar",
    "echarts_timeseries_line",
    "echarts_timeseries_bar",
    "table",
)

# Retry a request when Superset is briefly unavailable.
RETRY_STATUS_CODES = {429, 500, 502, 503, 504}


async def _sleep(seconds: float) -> None:
    """Wrapper so tests can skip the retry delay."""
    await asyncio.sleep(seconds)


class SupersetError(RuntimeError):
    """A call to Superset failed. The message is safe to show to the client."""


@dataclass(frozen=True)
class SupersetConfig:
    base_url: str
    username: str
    password: str = field(repr=False)


def _as_int(value: Any, name: str, minimum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be an integer") from None

    if number < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return number


class SupersetClient:
    """Thin wrapper around the Superset endpoints this server needs."""

    def __init__(self, config: SupersetConfig, transport: Optional[httpx.AsyncBaseTransport] = None):
        self._config = config
        self._http = httpx.AsyncClient(
            base_url=config.base_url,
            timeout=httpx.Timeout(connect=5.0, read=60.0, write=10.0, pool=5.0),
            transport=transport,
        )
        self._access_token: Optional[str] = None
        self._refresh_token: Optional[str] = None
        self._auth_lock = asyncio.Lock()

    @property
    def is_authenticated(self) -> bool:
        return self._access_token is not None

    async def close(self) -> None:
        await self._http.aclose()

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------

    async def authenticate(self) -> None:
        async with self._auth_lock:
            await self._login()

    async def ensure_authenticated(self) -> None:
        if not self.is_authenticated:
            await self.authenticate()

    async def _login(self) -> None:
        response = await self._send(
            "POST",
            "/api/v1/security/login",
            json={
                "username": self._config.username,
                "password": self._config.password,
                "provider": "db",
                "refresh": True,
            },
        )

        if response.status_code >= 400:
            raise SupersetError(f"Superset login failed with HTTP {response.status_code}")

        payload = response.json()
        token = payload.get("access_token")
        if not token:
            raise SupersetError("Superset login did not return an access token")

        self._access_token = token
        self._refresh_token = payload.get("refresh_token")
        logger.info("Logged in to Superset at %s", self._config.base_url)

    async def _refresh(self, stale_token: Optional[str]) -> None:
        """Refresh after a 401. Only one request does the work."""
        async with self._auth_lock:
            if self._access_token != stale_token:
                return  # another request already refreshed the token

            response = await self._send(
                "POST",
                "/api/v1/security/refresh",
                json={"refresh_token": self._refresh_token},
            )

            token = response.json().get("access_token") if response.status_code < 400 else None
            if not token:
                # Refresh token expired or revoked: start a new session.
                self._access_token = None
                self._refresh_token = None
                await self._login()
                return

            self._access_token = token

    # ------------------------------------------------------------------
    # HTTP plumbing
    # ------------------------------------------------------------------

    def _headers(self) -> dict[str, str]:
        if self._access_token is None:
            return {}
        return {"Authorization": f"Bearer {self._access_token}"}

    async def _send(self, method: str, path: str, retries: int = 2, **kwargs) -> httpx.Response:
        """Send a request, retrying network errors and 5xx/429 responses."""
        last_error: Optional[Exception] = None

        for attempt in range(retries + 1):
            try:
                response = await self._http.request(
                    method, path, headers=self._headers(), **kwargs
                )
            except httpx.HTTPError as exc:
                last_error = exc
            else:
                if response.status_code not in RETRY_STATUS_CODES or attempt == retries:
                    return response

            if attempt < retries:
                await _sleep(0.5 * (attempt + 1))

        raise SupersetError("Superset is unreachable") from last_error

    async def _request(self, method: str, path: str, **kwargs) -> Any:
        await self.ensure_authenticated()
        used_token = self._access_token

        response = await self._send(method, path, **kwargs)
        if response.status_code == 401 and self._refresh_token:
            await self._refresh(used_token)
            response = await self._send(method, path, **kwargs)

        if response.status_code >= 400:
            logger.warning("Superset %s %s returned HTTP %s", method, path, response.status_code)
            logger.debug("Superset response body: %s", response.text[:500])
            raise SupersetError(f"Superset request failed with HTTP {response.status_code}")

        if not response.content:
            return {}

        try:
            return response.json()
        except json.JSONDecodeError:
            raise SupersetError("Superset returned a response that was not JSON") from None

    # ------------------------------------------------------------------
    # Read endpoints
    # ------------------------------------------------------------------

    async def list_datasets(self, page: Any = 0, page_size: Any = 20) -> dict:
        page = _as_int(page, "page", 0)
        # Clamp instead of failing: the AI may ask for more than we allow.
        page_size = min(_as_int(page_size, "page_size", 1), MAX_PAGE_SIZE)

        return await self._request(
            "GET",
            "/api/v1/dataset/",
            params={"page": page, "page_size": page_size},
        )

    async def get_dataset(self, dataset_id: Any, include_rendered_sql: bool = True) -> dict:
        dataset_id = _as_int(dataset_id, "dataset_id", 1)

        return await self._request(
            "GET",
            f"/api/v1/dataset/{dataset_id}",
            # Flask only treats the literal string "true" as true.
            params={"include_rendered_sql": "true" if include_rendered_sql else "false"},
        )

    async def get_dataset_drill_info(self, dataset_id: Any) -> dict:
        dataset_id = _as_int(dataset_id, "dataset_id", 1)

        return await self._request("GET", f"/api/v1/dataset/{dataset_id}/drill_info/")

    async def get_possible_value_for_col(self, dataset_id: Any, column_name: Any) -> dict:
        dataset_id = _as_int(dataset_id, "dataset_id", 1)
        if not isinstance(column_name, str) or not column_name.strip():
            raise ValueError("column_name must be a non-empty string")

        # Column names can contain spaces and slashes, so encode the segment.
        column = quote(column_name, safe="")
        payload = await self._request(
            "GET",
            f"/api/v1/datasource/table/{dataset_id}/column/{column}/values/",
        )

        if isinstance(payload, dict):
            values = payload.get("result", [])
        else:
            values = payload

        if not isinstance(values, list):
            values = []

        return {
            "values": values[:MAX_DISTINCT_VALUES],
            "truncated": len(values) > MAX_DISTINCT_VALUES,
        }

    async def validate_sql(self, dataset_id: Any, expression: Any, clause: str = "WHERE") -> dict:
        dataset_id = _as_int(dataset_id, "dataset_id", 1)

        clause = str(clause).upper()
        if clause not in {"WHERE", "HAVING"}:
            raise ValueError("clause must be WHERE or HAVING")

        return await self._request(
            "POST",
            f"/api/v1/datasource/table/{dataset_id}/validate_expression/",
            json={
                "clause": clause,
                # Superset expects the matching lowercase expression type.
                "expression_type": clause.lower(),
                "expression": check_expression(expression),
            },
        )

    # ------------------------------------------------------------------
    # Chart creation
    # ------------------------------------------------------------------

    async def create_chart(
        self,
        slice_name: Any,
        datasource_id: Any,
        viz_type: str,
        metrics: Optional[list] = None,
        groupby: Optional[list] = None,
        time_column: Optional[str] = None,
        time_range: str = "No filter",
        time_grain: Optional[str] = None,
        row_limit: Any = 100,
        filters: Optional[list] = None,
        order_desc: bool = True,
        description: Optional[str] = None,
    ) -> dict:
        datasource_id = _as_int(datasource_id, "datasource_id", 1)
        row_limit = min(_as_int(row_limit, "row_limit", 1), MAX_ROW_LIMIT)

        if not isinstance(slice_name, str) or not slice_name.strip():
            raise ValueError("slice_name must be a non-empty string")

        if viz_type not in VIZ_TYPES:
            raise ValueError(f"viz_type must be one of: {', '.join(VIZ_TYPES)}")

        groupby = self._build_groupby(groupby)
        if viz_type in {"pie", "dist_bar", "table"} and not groupby:
            raise ValueError(f"viz_type '{viz_type}' requires at least one groupby column")

        params = self._build_params(
            viz_type=viz_type,
            datasource_id=datasource_id,
            metrics=metrics or ["count"],
            groupby=groupby,
            time_column=time_column,
            time_range=time_range,
            time_grain=time_grain,
            row_limit=row_limit,
            filters=filters or [],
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

    def _build_groupby(self, groupby: Optional[list]) -> list[str]:
        if groupby is None:
            return []
        if not isinstance(groupby, list):
            raise ValueError("groupby must be a list of column names")
        for column in groupby:
            if not isinstance(column, str) or not column.strip():
                raise ValueError("groupby must only contain column names")
        return groupby

    def _build_metric(self, metric: Any) -> Any:
        """Turn "count" or {column, aggregate, label} into what Superset wants."""
        if isinstance(metric, str):
            return metric

        if not isinstance(metric, dict):
            raise ValueError("each metric must be a saved metric name or an object")

        column = metric.get("column")
        if not isinstance(column, str) or not column.strip():
            raise ValueError("metric objects need a column")

        aggregate = str(metric.get("aggregate", "SUM")).upper()
        if aggregate not in ALLOWED_AGGREGATES:
            raise ValueError(
                f"aggregate must be one of: {', '.join(sorted(ALLOWED_AGGREGATES))}"
            )

        label = metric.get("label") or f"{aggregate}({column})"
        return {
            "expressionType": "SIMPLE",
            "column": {"column_name": column},
            "aggregate": aggregate,
            "label": label,
            "optionName": f"metric_{column}_{aggregate}",
        }

    def _build_filter(self, item: Any) -> dict:
        if not isinstance(item, dict):
            raise ValueError("each filter must be an object with column and operator")

        column = item.get("column")
        if not isinstance(column, str) or not column.strip():
            raise ValueError("filter objects need a column")

        operator = str(item.get("operator", "==")).upper()
        if operator not in ALLOWED_OPERATORS:
            raise ValueError(
                f"filter operator must be one of: {', '.join(sorted(ALLOWED_OPERATORS))}"
            )

        return {
            "expressionType": "SIMPLE",
            "subject": column,
            "operator": operator,
            "comparator": item.get("value"),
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
        built_metrics = [self._build_metric(metric) for metric in metrics]
        built_filters = [self._build_filter(item) for item in filters]

        params = {
            "datasource": f"{datasource_id}__table",
            "viz_type": viz_type,
            "adhoc_filters": built_filters,
            "row_limit": row_limit,
        }

        if viz_type == "big_number_total":
            params.update(
                {
                    "metric": built_metrics[0],
                    "time_range": time_range,
                }
            )

        elif viz_type == "pie":
            params.update(
                {
                    "groupby": groupby,
                    "metric": built_metrics[0],
                    "time_range": time_range,
                    "show_labels": True,
                    "show_legend": True,
                    "donut": False,
                }
            )

        elif viz_type == "dist_bar":
            params.update(
                {
                    "groupby": groupby,
                    "metrics": built_metrics,
                    "order_desc": order_desc,
                    "show_legend": True,
                }
            )

        elif viz_type in {"echarts_timeseries_line", "echarts_timeseries_bar"}:
            if not time_column:
                raise ValueError(f"{viz_type} requires a time_column")
            params.update(
                {
                    "x_axis": time_column,
                    "time_grain_sqla": time_grain or "P1D",
                    "time_range": time_range,
                    "metrics": built_metrics,
                    "groupby": groupby,
                    "order_desc": order_desc,
                    "x_axis_sort_asc": True,
                    "show_legend": True,
                    "rich_tooltip": True,
                }
            )

        elif viz_type == "table":
            params.update(
                {
                    "query_mode": "aggregate",
                    "groupby": groupby,
                    "metrics": built_metrics,
                    "time_range": time_range,
                    "order_desc": order_desc,
                    "show_totals": True,
                }
            )

        return params
