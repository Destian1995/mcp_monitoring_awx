#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."

docker compose exec -T webui python - <<'PY'
import asyncio

from open_webui.models.config import Config


async def repair_connector():
    connections = await Config.get("tool_server.connections", [])
    if not isinstance(connections, list):
        raise RuntimeError("Unexpected Open WebUI connector configuration")

    changed = False
    for connection in connections:
        if (connection.get("info") or {}).get("id") == "monitoring_awx" and connection.get("type") == "mcp":
            if not isinstance(connection.get("path"), str):
                connection["path"] = "openapi.json"
                changed = True

    if changed:
        await Config.upsert({"tool_server.connections": connections})
        print("Monitoring AWX connector configuration repaired.")
    else:
        print("Monitoring AWX connector does not require the path repair.")


asyncio.run(repair_connector())
PY

docker compose up -d --force-recreate webui
