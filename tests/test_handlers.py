import json

from superset_mcp.client import SupersetError
from superset_mcp.handlers import ToolHandler
from tests.helpers import run


class FakeClient:
    """Stands in for SupersetClient so handlers can be tested alone."""

    def __init__(self):
        self.calls = []

    async def list_datasets(self, **kwargs):
        self.calls.append(("list_datasets", kwargs))
        return {"result": [{"id": 1}]}

    async def get_dataset(self, **kwargs):
        self.calls.append(("get_dataset", kwargs))
        return {"id": kwargs["dataset_id"]}

    async def get_dataset_drill_info(self, **kwargs):
        return {}

    async def get_possible_value_for_col(self, **kwargs):
        return {"values": [], "truncated": False}

    async def validate_sql(self, **kwargs):
        return {"message": "OK"}

    async def create_chart(self, **kwargs):
        raise SupersetError("Superset request failed with HTTP 403")


def test_unknown_tool_returns_an_error():
    handler = ToolHandler(FakeClient())

    result = run(handler.execute("does_not_exist", {}))

    assert json.loads(result[0].text)["error"].startswith("Unknown tool")


def test_successful_call_returns_json():
    client = FakeClient()
    handler = ToolHandler(client)

    result = run(handler.execute("list_datasets", {"page": 2, "page_size": 5}))

    assert json.loads(result[0].text) == {"result": [{"id": 1}]}
    assert client.calls == [("list_datasets", {"page": 2, "page_size": 5})]


def test_superset_error_is_shown_to_the_client():
    handler = ToolHandler(FakeClient())

    result = run(handler.execute("create_chart", {"slice_name": "x"}))

    assert json.loads(result[0].text) == {"error": "Superset request failed with HTTP 403"}


def test_unexpected_error_returns_a_generic_message():
    class BrokenClient(FakeClient):
        async def list_datasets(self, **kwargs):
            raise RuntimeError("connection string with a password")

    handler = ToolHandler(BrokenClient())

    result = run(handler.execute("list_datasets", {}))

    assert json.loads(result[0].text) == {"error": "The server could not complete the request"}


def test_missing_arguments_are_reported_by_the_client():
    class StrictClient(FakeClient):
        async def get_dataset(self, **kwargs):
            raise ValueError("dataset_id must be an integer")

    handler = ToolHandler(StrictClient())

    result = run(handler.execute("get_dataset", {}))

    assert json.loads(result[0].text) == {"error": "dataset_id must be an integer"}
