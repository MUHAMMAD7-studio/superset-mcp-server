from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from superset_mcp.auth import BearerAuthMiddleware, current_token

TOKEN = "t" * 40


def build_app() -> Starlette:
    async def mcp_endpoint(request):
        return JSONResponse({"token": current_token()})

    async def healthz(request):
        return JSONResponse({"status": "ok"})

    return Starlette(
        routes=[
            Route("/mcp", mcp_endpoint, methods=["GET", "POST"]),
            Route("/healthz", healthz),
        ],
        middleware=[Middleware(BearerAuthMiddleware, token=TOKEN)],
    )


def test_mcp_rejects_missing_token():
    response = TestClient(build_app()).post("/mcp")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_mcp_rejects_wrong_token():
    client = TestClient(build_app())
    response = client.post("/mcp", headers={"Authorization": "Bearer wrong-token"})
    assert response.status_code == 401


def test_mcp_rejects_non_bearer_scheme():
    client = TestClient(build_app())
    response = client.post("/mcp", headers={"Authorization": f"Basic {TOKEN}"})
    assert response.status_code == 401


def test_mcp_accepts_valid_token():
    client = TestClient(build_app())
    response = client.post("/mcp", headers={"Authorization": f"Bearer {TOKEN}"})
    assert response.status_code == 200


def test_current_token_is_visible_inside_the_endpoint():
    # Guards the contextvar hand-off from the middleware to the tool handler.
    client = TestClient(build_app())
    response = client.post("/mcp", headers={"Authorization": f"Bearer {TOKEN}"})
    assert response.json()["token"] == TOKEN


def test_health_endpoint_does_not_need_a_token():
    response = TestClient(build_app()).get("/healthz")
    assert response.status_code == 200
