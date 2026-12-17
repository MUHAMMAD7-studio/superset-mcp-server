import json

import httpx
import pytest

from superset_mcp.client import SupersetError
from tests.helpers import login_response, make_client, run


def record_superset(requests, routes=None):
    """Build a fake Superset handler that records every request it sees."""
    routes = routes or {}

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/api/v1/security/login":
            return login_response()
        route = routes.get(request.url.path)
        if route is None:
            return httpx.Response(404, json={"message": "not found"})
        return route(request)

    return handler


def test_list_datasets_clamps_page_size(superset_config):
    requests = []
    routes = {"/api/v1/dataset/": lambda request: httpx.Response(200, json={"result": []})}
    client = make_client(superset_config, record_superset(requests, routes))

    run(client.list_datasets(page=1, page_size=5000))

    assert requests[-1].url.params["page"] == "1"
    assert requests[-1].url.params["page_size"] == "100"


def test_list_datasets_rejects_negative_page(superset_config):
    client = make_client(superset_config, record_superset([]))

    with pytest.raises(ValueError):
        run(client.list_datasets(page=-1))


def test_get_dataset_sends_lowercase_boolean(superset_config):
    requests = []
    routes = {"/api/v1/dataset/7": lambda request: httpx.Response(200, json={"id": 7})}
    client = make_client(superset_config, record_superset(requests, routes))

    run(client.get_dataset(7))

    assert requests[-1].url.params["include_rendered_sql"] == "true"


def test_column_name_is_url_encoded(superset_config):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/api/v1/security/login":
            return login_response()
        return httpx.Response(200, json={"result": ["2026-01-01"]})

    client = make_client(superset_config, handler)

    result = run(client.get_possible_value_for_col(3, "Order Date/Region"))

    assert b"Order%20Date%2FRegion" in requests[-1].url.raw_path
    assert result["values"] == ["2026-01-01"]


def test_column_values_are_truncated(superset_config):
    values = list(range(250))
    routes = {
        "/api/v1/datasource/table/3/column/status/values/": lambda request: httpx.Response(
            200, json={"result": values}
        )
    }
    requests = []
    client = make_client(superset_config, record_superset(requests, routes))

    result = run(client.get_possible_value_for_col(3, "status"))

    assert len(result["values"]) == 100
    assert result["truncated"] is True


def test_401_refreshes_the_token_once(superset_config, monkeypatch):
    monkeypatch.setattr("superset_mcp.client._sleep", fake_sleep)
    calls = {"dataset": 0, "refresh": 0}

    def dataset(request: httpx.Request) -> httpx.Response:
        calls["dataset"] += 1
        if request.headers["authorization"] == "Bearer access-token":
            return httpx.Response(401, json={"msg": "expired"})
        return httpx.Response(200, json={"result": ["ok"]})

    def refresh(request: httpx.Request) -> httpx.Response:
        calls["refresh"] += 1
        return httpx.Response(200, json={"access_token": "access-token-2"})

    routes = {"/api/v1/security/refresh": refresh, "/api/v1/dataset/": dataset}
    client = make_client(superset_config, record_superset([], routes))

    result = run(client.list_datasets())

    assert result == {"result": ["ok"]}
    assert calls == {"dataset": 2, "refresh": 1}


def test_server_error_is_retried(superset_config, monkeypatch):
    monkeypatch.setattr("superset_mcp.client._sleep", fake_sleep)
    attempts = {"count": 0}

    def dataset(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(503, text="upstream unavailable")
        return httpx.Response(200, json={"result": []})

    routes = {"/api/v1/dataset/": dataset}
    client = make_client(superset_config, record_superset([], routes))

    result = run(client.list_datasets())

    assert result == {"result": []}
    assert attempts["count"] == 2


def test_error_message_does_not_leak_the_response_body(superset_config):
    routes = {
        "/api/v1/dataset/": lambda request: httpx.Response(
            400, text="internal-sql-detail-that-should-not-leak"
        )
    }
    client = make_client(superset_config, record_superset([], routes))

    with pytest.raises(SupersetError) as error:
        run(client.list_datasets())

    assert "internal-sql-detail" not in str(error.value)
    assert "400" in str(error.value)


def test_create_chart_builds_superset_params(superset_config):
    captured = {}

    def create(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(201, json={"id": 99})

    routes = {"/api/v1/chart/": create}
    client = make_client(superset_config, record_superset([], routes))

    run(
        client.create_chart(
            slice_name="Revenue by Region",
            datasource_id=42,
            viz_type="pie",
            metrics=[{"column": "revenue", "aggregate": "sum", "label": "Revenue"}],
            groupby=["region"],
            row_limit=500_000,
        )
    )

    params = json.loads(captured["params"])
    assert captured["slice_name"] == "Revenue by Region"
    assert captured["datasource_id"] == 42
    assert params["row_limit"] == 10_000
    assert params["metric"]["aggregate"] == "SUM"
    assert params["groupby"] == ["region"]


def test_create_chart_requires_groupby_for_pie(superset_config):
    client = make_client(superset_config, record_superset([]))

    with pytest.raises(ValueError):
        run(client.create_chart("title", 1, "pie"))


def test_create_chart_rejects_unknown_aggregate(superset_config):
    client = make_client(superset_config, record_superset([]))

    with pytest.raises(ValueError):
        run(
            client.create_chart(
                "title",
                1,
                "pie",
                metrics=[{"column": "revenue", "aggregate": "DROP TABLE"}],
                groupby=["region"],
            )
        )


def test_time_series_requires_time_column(superset_config):
    client = make_client(superset_config, record_superset([]))

    with pytest.raises(ValueError):
        run(client.create_chart("title", 1, "echarts_timeseries_line"))


async def fake_sleep(delay):
    return None
