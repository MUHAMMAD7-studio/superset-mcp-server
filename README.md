# Superset MCP Server

A [Model Context Protocol (MCP)](https://modelcontextprotocol.io) server that exposes Apache Superset datasets, metrics, and chart creation capabilities to AI assistants.

## Overview

This server acts as a bridge between MCP-compatible clients (e.g., Claude, Cursor, or other AI tools) and your Apache Superset instance. It allows an AI to:

- **Discover datasets** — browse available Superset datasets with pagination
- **Inspect schemas** — fetch dataset metadata, columns, metrics, and rendered SQL
- **Explore data** — get distinct values for columns and validate SQL expressions
- **Create charts** — generate Superset charts (KPIs, pies, bar charts, time series, tables) via natural language requests

## Architecture

```
┌─────────────┐     MCP Protocol      ┌─────────────────┐     REST API      ┌─────────────────┐
│   AI Client │ ◄──────────────────► │  Superset MCP   │ ◄───────────────► │ Apache Superset │
│  (stdio/HTTP)│    (tools/calls)    │     Server      │   (Bearer token)  │                 │
└─────────────┘                     └─────────────────┘                   └─────────────────┘
```

### Transport Modes

| Transport | Use Case | Authentication |
|-----------|----------|----------------|
| `stdio` | Local desktop AI clients (Claude Desktop, etc.) | **Disabled** — local process trust |
| `streamable-http` | Remote/cloud deployments, shared services | **Bearer token** via `MCP_AUTH_TOKEN` |

### Project Structure

| File | Purpose |
|------|---------|
| `app.py` | Entry point, transport wiring, lifecycle management |
| `auth.py` | Bearer-token auth middleware & verification (HTTP only) |
| `handlers.py` | Tool routing and execution logic |
| `tools.py` | MCP tool schema definitions (what the AI sees) |
| `SupersetClient.py` | Async HTTP client for Superset REST API |
| `deployment.yaml` | Kubernetes Deployment + Service (GKE-ready) |
| `backendConfig.yaml` | GCP Ingress health-check configuration |
| `mcp-secrets.yaml` | External Secrets (GCP Secret Manager) sync |

## Available Tools

### Data Discovery

| Tool | Description |
|------|-------------|
| `list_datasets` | List all datasets with pagination (`page`, `page_size`) |
| `get_dataset` | Fetch a dataset by ID, including columns, metrics, and rendered SQL |
| `get_dataset_drill_info` | Get drill-down metadata for a dataset |
| `get_possible_value_for_col` | Fetch distinct values for a column (useful for understanding categorical data) |
| `validate_sql` | Validate a SQL expression (WHERE / HAVING clause) against a dataset |

### Chart Creation

| Tool | Description |
|------|-------------|
| `create_chart` | Create a Superset chart from LLM-friendly parameters |

**Supported `viz_type` values:**

- `big_number_total` — Single KPI / metric
- `pie` — Proportion/share of categories
- `dist_bar` — Categorical comparison (bar chart)
- `echarts_timeseries_line` — Time-series line chart
- `echarts_timeseries_bar` — Time-series bar chart
- `table` — Tabular breakdown with aggregation

## Quick Start (Local)

### 1. Install Dependencies

```bash
pip install mcp httpx starlette uvicorn python-dotenv
```

### 2. Configure Environment

Create a `.env` file:

```bash
# Superset credentials
SUPERSET_BASE_URL=https://your-superset.example.com
SUPERSET_USERNAME=admin
SUPERSET_PASSWORD=your-password

# For HTTP transport only (optional locally)
MCP_AUTH_TOKEN=your-secure-random-token-min-8-chars
```

### 3. Run

**stdio mode** (for Claude Desktop, etc.):

```bash
python app.py --transport stdio
```

**HTTP mode** (for remote access):

```bash
python app.py --transport streamable-http --host 0.0.0.0 --port 5008
```

## Configuration Reference

### Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `SUPERSET_BASE_URL` | ✅ | — | Superset instance URL |
| `SUPERSET_USERNAME` | ✅ | — | Superset login username |
| `SUPERSET_PASSWORD` | ✅ | — | Superset login password |
| `MCP_AUTH_TOKEN` | ❌ | — | Bearer token for HTTP transport (min 8 chars) |
| `MCP_TRANSPORT` | ❌ | `streamable-http` | Default transport if `--transport` omitted |
| `MCP_HOST` | ❌ | `0.0.0.0` | HTTP bind host |
| `MCP_PORT` | ❌ | `5008` | HTTP bind port |

### Command-Line Arguments

```bash
python app.py   --transport streamable-http   --host 0.0.0.0   --port 5008
```

CLI flags override environment variables.

## Deployment (Kubernetes / GKE)

### Prerequisites

- GKE cluster with [External Secrets Operator](https://external-secrets.io) installed
- A GCP Secret Manager secret named `Superset-AdminPassword` containing:
  - `SUPERSET_BASE_URL`
  - `SUPERSET_USERNAME`
  - `SUPERSET_PASSWORD`
  - `MCP_AUTH_TOKEN`

### Deploy

```bash
kubectl apply -f mcp-secrets.yaml      # ExternalSecret → K8s Secret sync
kubectl apply -f backendConfig.yaml    # GCP health-check config
kubectl apply -f deployment.yaml       # Deployment + Service
```

### Expose via Ingress

The service expects a GCP Ingress with the `BackendConfig` attached for health checks on `/healthz:5008`.

```yaml
# Example Ingress snippet
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: superset-mcp-ingress
  namespace: superset
  annotations:
    kubernetes.io/ingress.class: gce
spec:
  rules:
  - host: mcp.your-domain.com
    http:
      paths:
      - path: /*
        pathType: ImplementationSpecific
        backend:
          service:
            name: superset-mcp-svc
            port:
              number: 5008
```

## Authentication

### stdio Transport

Authentication is **completely disabled**. The server assumes the local process is trusted.

### streamable-http Transport

If `MCP_AUTH_TOKEN` is set and ≥ 8 characters, all `/mcp/*` endpoints require:

```
Authorization: Bearer <MCP_AUTH_TOKEN>
```

Requests without a valid token receive `401 Unauthorized`.

**Security note:** If `MCP_AUTH_TOKEN` is not set, the server logs a warning and starts unprotected. Always set a strong token before exposing the server publicly.

## API Usage Examples

### List Datasets

```json
{
  "name": "list_datasets",
  "arguments": {
    "page": 0,
    "page_size": 20
  }
}
```

### Create a Pie Chart

```json
{
  "name": "create_chart",
  "arguments": {
    "slice_name": "Revenue by Region",
    "datasource_id": 42,
    "viz_type": "pie",
    "groupby": ["region"],
    "metrics": [{"column": "revenue", "aggregate": "SUM", "label": "Total Revenue"}],
    "time_range": "Last 30 days",
    "row_limit": 100
  }
}
```

### Create a Time-Series Line Chart

```json
{
  "name": "create_chart",
  "arguments": {
    "slice_name": "Daily Active Users",
    "datasource_id": 7,
    "viz_type": "echarts_timeseries_line",
    "time_column": "event_date",
    "time_grain": "P1D",
    "metrics": [{"column": "user_id", "aggregate": "COUNT_DISTINCT", "label": "DAU"}],
    "time_range": "Last 90 days",
    "filters": [{"column": "platform", "operator": "==", "value": "mobile"}]
  }
}
```

### Validate a SQL Expression

```json
{
  "name": "validate_sql",
  "arguments": {
    "dataset_id": 42,
    "expression": "revenue > 1000 AND region = 'EMEA'",
    "clause": "WHERE"
  }
}
```

## Health Checks

- **Liveness:** `GET /healthz` — returns `200` once Superset auth is successful, `503` during startup or if auth failed
- **Readiness:** Kubernetes probe on `/healthz:5008`
- **GCP BackendConfig:** Configured for 15s interval, 5s timeout, 2 healthy / 3 unhealthy thresholds

## Development

### Running Tests

*(Add your test framework here — e.g., `pytest`)*

```bash
pytest tests/
```

### Logging

The server logs to `stderr` in a structured format:

```
2026-08-12T21:01:00 - INFO - ✅ Superset client and ToolHandler initialized
2026-08-12T21:01:00 - WARNING - [AUTH] MCP_AUTH_TOKEN is not set — /mcp is UNPROTECTED
```

Audit events (e.g., chart creation) are logged at `INFO` level with an `[AUDIT]` prefix.

## Security Considerations

1. **Always set `MCP_AUTH_TOKEN`** for HTTP deployments. Use a cryptographically random string of 32+ characters.
2. **Secrets management** — Never commit credentials. The provided K8s manifests use External Secrets Operator to sync from GCP Secret Manager.
3. **Network policies** — Restrict ingress to the MCP service to trusted AI client IPs or VPCs.
4. **Superset permissions** — The Superset user should have the minimum required permissions (typically `Gamma` + dataset access, or a custom role).

## License

*(Add your license here)*

## Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| `Superset authentication failed` | Wrong credentials or base URL | Check `SUPERSET_BASE_URL`, `USERNAME`, `PASSWORD` |
| `401 Unauthorized` on `/mcp` | Missing or wrong `MCP_AUTH_TOKEN` | Verify the `Authorization: Bearer ...` header matches |
| `ToolHandler is not initialized` | Superset auth failed during startup | Check server logs for the original auth error |
| Health check returns `503` | Server still starting or Superset unreachable | Wait for startup; verify network connectivity to Superset |
