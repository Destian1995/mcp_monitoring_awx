FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements-linux.lock ./
COPY offline/wheels/ /wheelhouse/
RUN python -m pip install --no-cache-dir --no-index --find-links=/wheelhouse \
    --require-hashes -r requirements-linux.lock \
    && python -m pip check

RUN groupadd --system app && useradd --system --gid app app
COPY --chown=root:app monitoring_mcp ./monitoring_mcp
RUN chmod -R g+rX /app/monitoring_mcp
USER app
RUN python -c 'from monitoring_mcp.server import mcp'

ENTRYPOINT ["python", "-m", "monitoring_mcp.server"]
