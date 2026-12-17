# Superset MCP Server

An MCP server that lets AI assistants (Claude, Cursor, etc.) read Apache Superset
datasets and create charts through Superset's REST API.

## What the AI can do

| Tool | Purpose |
|------|---------|
| `list_datasets` | List datasets (tables) with pagination |
| `get_dataset` | Get one dataset with columns, metrics and rendered SQL |
| `get_dataset_drill_info` | Get drill-down information for a dataset |
| `get_possible_value_for_col` | Get sample values for a column (max 100) |
| `validate_sql` | Check a single WHERE / HAVING condition |
| `create_chart` | Create a chart: KPI, pie, bar, line, time-series bar, table |

## Project layout

```
superset_mcp/
  main.py        entry point, CLI, HTTP app, stdio mode
  server.py      MCP server: tool list and call routing
  handlers.py    runs one tool call and turns errors into responses
  tools.py       tool schemas shown to the AI
  client.py      Superset REST client, auth, retries, input limits
  auth.py        bearer token middleware for the HTTP transport
  config.py      environment variables and startup checks
  validation.py  checks for SQL expressions
tests/           pytest tests, no Superset instance needed
deploy/          Kubernetes manifests (GKE)
```

The flow for one tool call:

```
AI client -> auth middleware -> server.call_tool -> handlers -> client -> Superset
```

## Setup

Requires Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env    # then fill in the values
```

### Environment variables

| Variable | Required | Description |
|----------|----------|-------------|
| `SUPERSET_BASE_URL` | yes | Superset URL, e.g. `https://superset.example.com` |
| `SUPERSET_USERNAME` | yes | Superset login |
| `SUPERSET_PASSWORD` | yes | Superset password |
| `MCP_AUTH_TOKEN` | HTTP only | Bearer token, at least 32 characters (`openssl rand -hex 32`) |
| `MCP_ALLOW_UNAUTHENTICATED` | no | Set to `true` to run the HTTP server without a token. Local development only. |
| `MCP_TRANSPORT` | no | `streamable-http` (default) or `stdio` |
| `MCP_HOST` | no | Bind address, default `0.0.0.0` |
| `MCP_PORT` | no | Bind port, default `5008` |

CLI flags (`--transport`, `--host`, `--port`) override the environment.

## Running

Local desktop client over stdio (no network, no auth):

```bash
python -m superset_mcp.main --transport stdio
```

HTTP server:

```bash
export MCP_AUTH_TOKEN=$(openssl rand -hex 32)
python -m superset_mcp.main --transport streamable-http --port 5008
```

Every request to `/mcp` must then send `Authorization: Bearer <MCP_AUTH_TOKEN>`.

### Endpoints

| Path | Auth | Meaning |
|------|------|---------|
| `/mcp` | Bearer token | MCP endpoint |
| `/healthz` | none | Liveness. Returns 200 while the process is up. Does not call Superset. |
| `/readyz` | none | Readiness. Returns 200 once logged in to Superset, 503 before that. |

At startup the server begins serving immediately and logs in to Superset in the
background, retrying until it succeeds. A Superset outage therefore makes pods
unready, not unhealthy, so Kubernetes does not restart them.

## Tests

```bash
pytest
```

The tests use a fake Superset (`httpx.MockTransport`), so they run offline.

## Deploying to Kubernetes

The manifests assume a GKE cluster with the External Secrets Operator installed.

1. Store the four values in GCP Secret Manager under the name `superset-mcp`
   (see the comment at the top of `deploy/external-secret.yaml`).
2. Push the image and update the `image:` field in `deploy/deployment.yaml`.
3. Apply the manifests:

```bash
kubectl apply -f deploy/external-secret.yaml
kubectl apply -f deploy/backendconfig.yaml
kubectl apply -f deploy/deployment.yaml
```

The Service is `superset-mcp-svc` on port `5008` and expects a GCP Ingress with
the `superset-mcp-backendconfig` BackendConfig attached.

## Security notes

- The Superset user is shared by everyone who can reach the MCP server. Give it
  a dedicated Superset account with access only to the datasets it needs, for
  example a custom role that can read datasets and write charts.
- `MCP_AUTH_TOKEN` is a single shared secret. Anyone holding it can use every
  tool as that Superset user. Rotate it by updating the secret and restarting
  the pods.
- Chart creation and SQL validation are logged at INFO level with an `[AUDIT]`
  prefix. The token itself is never logged.
- `validate_sql` only accepts a single condition. Semicolons, SQL comments and
  known dangerous functions are rejected in `validation.py`.

## License

MIT, see `LICENSE`.
