FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements-linux.lock ./
COPY offline/wheels/ /wheelhouse/
RUN python -m pip install --no-cache-dir --no-index --find-links=/wheelhouse \
    --require-hashes -r requirements-linux.lock \
    && python -m pip check

COPY monitoring_mcp ./monitoring_mcp
RUN groupadd --system app && useradd --system --gid app app
USER app

ENTRYPOINT ["python", "-m", "monitoring_mcp.server"]
