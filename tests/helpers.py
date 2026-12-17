"""Small helpers shared by the tests."""

import asyncio

import httpx

from superset_mcp.client import SupersetClient, SupersetConfig


def superset_config() -> SupersetConfig:
    return SupersetConfig(
        base_url="https://superset.example.com",
        username="admin",
        password="secret",
    )


def make_client(config: SupersetConfig, handler) -> SupersetClient:
    return SupersetClient(config, transport=httpx.MockTransport(handler))


def login_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={"access_token": "access-token", "refresh_token": "refresh-token"},
    )


def run(coroutine):
    """Run one coroutine to completion. Keeps the tests free of async plugins."""
    return asyncio.run(coroutine)
