import pytest

from superset_mcp.client import SupersetConfig


@pytest.fixture
def superset_config() -> SupersetConfig:
    return SupersetConfig(
        base_url="https://superset.example.com",
        username="admin",
        password="secret",
    )
