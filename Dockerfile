FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .
COPY SupersetClient.py .
COPY auth.py .
COPY tools.py .
COPY handler.py .
#COPY .env .

ENV MCP_TRANSPORT=streamable-http

CMD ["python", "app.py"]
