import os
import httpx
from fastmcp import FastMCP
from dotenv import load_dotenv

mcp = FastMCP("superset-mcp")

# Load .env file before reading env vars
load_dotenv()

client = httpx.AsyncClient(timeout=30)
BASE_URL = os.environ.get("SUPERSET_BASE_URL")
if not BASE_URL:
    raise RuntimeError("Environment variable SUPERSET_BASE_URL is not set. Example: export SUPERSET_BASE_URL=http://localhost:8088")

async def ensure_auth():
    if "Authorization" not in client.headers:
        r = await client.post(
            f"{BASE_URL}/api/v1/security/login",
            json={
                "username": os.environ["SUPERSET_USERNAME"],
                "password": os.environ["SUPERSET_PASSWORD"],
                "provider": "db",
                "refresh": True,
            },
        )
        r.raise_for_status()
        data = r.json()
        client.headers["Authorization"] = f"Bearer {data['access_token']}"

@mcp.tool()
async def list_datasets(page: int = 0, page_size: int =20) -> str:
    """List all Datasets"""
    await ensure_auth()
    r = await client.get(f"{BASE_URL}/api/v1/dataset/", params={"page": page, "page_size": page_size})
    return r.text

if __name__ == "__main__":
    mcp.run(transport="stdio")  # or "sse" for HTTP