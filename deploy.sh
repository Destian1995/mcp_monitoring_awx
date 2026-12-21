#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: ./deploy.sh [--bind IPv4] [--offline] [--gpu]

  Default      Deploy Open WebUI and MCP on localhost:3000.
  --bind IPv4  Bind the UI to the selected internal server address.
  --offline    Use previously loaded container images only.
  --gpu        Also launch local Qwen from a GGUF file and NVIDIA GPU.
EOF
}

offline=false
gpu=false
bind_address=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --offline) offline=true; shift ;;
        --gpu) gpu=true; shift ;;
        --bind)
            if [[ $# -lt 2 ]]; then usage >&2; exit 2; fi
            bind_address=$2
            shift 2
            ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done

cd -- "$(dirname -- "$0")"

offline_bundle=false
if [[ -f offline/artifacts.json ]]; then
    offline_bundle=true
    offline=true
    printf 'Using the bundled offline deployment files.\n'
fi

for executable in docker python3; do
    if ! command -v "$executable" >/dev/null 2>&1; then
        printf 'Required executable not found: %s\n' "$executable" >&2
        exit 1
    fi
done

if ! docker info --format '{{.ServerVersion}}' >/dev/null; then
    printf 'Cannot connect to Docker. Check that the Docker service is running and your account has access.\n' >&2
    exit 1
fi
if [[ "$offline" == true ]]; then
    bash scripts/install-compose.sh --offline
else
    bash scripts/install-compose.sh
fi

bash scripts/init-env.sh

if [[ -n "$bind_address" ]]; then
    python3 -c 'import ipaddress, sys; ipaddress.IPv4Address(sys.argv[1])' "$bind_address"
    if grep -q '^WEBUI_BIND=' .env; then
        sed -i "s/^WEBUI_BIND=.*/WEBUI_BIND=$bind_address/" .env
    else
        printf '\nWEBUI_BIND=%s\n' "$bind_address" >> .env
    fi
fi

compose=(docker compose)
services=(webui mcp)
if [[ "$gpu" == true ]]; then
    compose+=(--profile gpu)
    services+=(llm)
    if ! command -v nvidia-smi >/dev/null 2>&1 || ! nvidia-smi -L; then
        printf 'GPU mode requires a visible NVIDIA GPU and its driver.\n' >&2
        exit 1
    fi
    "${compose[@]}" config --format json llm | python3 -c '
import json, sys
from pathlib import Path
service = json.load(sys.stdin)["services"]["llm"]
mount = next(item for item in service["volumes"] if item["target"] == "/models")
command = service["command"]
name = command[command.index("--model") + 1].removeprefix("/models/")
model = Path(mount["source"]) / name
if not model.is_file():
    sys.exit(f"Local GGUF file not found: {model}")
print(f"Local model: {model.name}")
'
fi

"${compose[@]}" config --quiet

if [[ "$offline_bundle" == true ]]; then
    python3 scripts/load-offline.py
fi

ensure_image() {
    local image=$1
    if docker image inspect "$image" >/dev/null 2>&1; then
        printf 'Using local image: %s\n' "$image"
    elif [[ "$offline" == true ]]; then
        printf 'Image is missing in offline mode: %s. Load it using docker load.\n' "$image" >&2
        return 1
    else
        docker pull "$image"
    fi
}

webui_image=$("${compose[@]}" config --images webui)
ensure_image "$webui_image"
if [[ "$gpu" == true ]]; then
    llm_image=$("${compose[@]}" config --images llm)
    ensure_image "$llm_image"
fi

mcp_image=$("${compose[@]}" config --images mcp)
if [[ "$offline_bundle" == true ]]; then
    # Build from the loaded Python image and locally bundled wheels.
    if docker buildx version >/dev/null 2>&1; then
        docker build --network none --pull=false -t "$mcp_image" .
    else
        DOCKER_BUILDKIT=0 docker build --network none --pull=false -t "$mcp_image" .
    fi
elif [[ "$offline" == true ]]; then
    ensure_image "$mcp_image"
elif docker buildx version >/dev/null 2>&1; then
    docker build -t "$mcp_image" .
else
    # Docker 20.10 may have neither Compose nor Buildx preinstalled.
    DOCKER_BUILDKIT=0 docker build -t "$mcp_image" .
fi

"${compose[@]}" up -d --no-build "${services[@]}"

ui_url=$("${compose[@]}" config --format json webui | python3 -c '
import json, sys
port = json.load(sys.stdin)["services"]["webui"]["ports"][0]
host = port.get("host_ip") or "127.0.0.1"
if host == "0.0.0.0":
    host = "127.0.0.1"
published = port["published"]
print(f"http://{host}:{published}")
')

printf 'Waiting for services to start...\n'
ready=false
for (( attempt=1; attempt<=100; attempt++ )); do
    if python3 -c 'import sys, urllib.request; opener=urllib.request.build_opener(urllib.request.ProxyHandler({})); opener.open(sys.argv[1], timeout=2).close()' "$ui_url/health" >/dev/null 2>&1 \
        && "${compose[@]}" exec -T mcp python -m monitoring_mcp.check >/dev/null 2>&1; then
        if [[ "$gpu" == false ]] || "${compose[@]}" exec -T mcp python -c 'import urllib.request; urllib.request.urlopen("http://llm:8080/health", timeout=3).close()' >/dev/null 2>&1; then
            ready=true
            break
        fi
    fi
    sleep 3
done

if [[ "$ready" != true ]]; then
    printf 'Services did not pass startup checks. See container logs below.\n' >&2
    "${compose[@]}" ps
    "${compose[@]}" logs --tail=40 "${services[@]}"
    exit 1
fi

"${compose[@]}" ps
"${compose[@]}" exec -T mcp python -m monitoring_mcp.check
printf '\nOpen WebUI is ready: %s\n' "$ui_url"
if [[ "$gpu" == false ]]; then
    printf 'The UI and MCP are running. Connect a local GPU model to enable chat and delegation.\n'
fi
printf 'Configure internal AWX/Prometheus endpoints and tokens in .env, then run this script again to apply.\n'
