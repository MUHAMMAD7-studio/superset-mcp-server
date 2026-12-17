FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MCP_TRANSPORT=streamable-http

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY superset_mcp ./superset_mcp

# Run as a normal user, never as root.
RUN useradd --create-home --uid 10001 appuser
USER appuser

EXPOSE 5008

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5008/healthz', timeout=3)"

CMD ["python", "-m", "superset_mcp.main"]
