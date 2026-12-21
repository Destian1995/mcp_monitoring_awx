FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY monitoring_mcp ./monitoring_mcp
RUN groupadd --system app && useradd --system --gid app app
USER app

ENTRYPOINT ["python", "-m", "monitoring_mcp.server"]
