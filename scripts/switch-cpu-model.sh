#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."

model_alias=${1:-qwen17b-cpu}
case "$model_alias" in
    qwen17b-cpu)
        tag=qwen3-1.7b-cpu
        filename=Qwen3-1.7B-Q4_K_M.gguf
        checksum=b139949c5bd74937ad8ed8c8cf3d9ffb1e99c866c823204dc42c0d91fa181897
        ;;
    qwen4b-cpu)
        tag=qwen3-4b-cpu
        filename=Qwen3-4B-Instruct-2507-Q4_K_M.gguf
        checksum=3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597
        ;;
    *)
        printf 'Usage: %s [qwen17b-cpu|qwen4b-cpu]\n' "$0" >&2
        exit 2
        ;;
esac

model_dir=$(docker compose --profile cpu config --format json llm-cpu | python3 -c '
import json, sys
service = json.load(sys.stdin)["services"]["llm-cpu"]
print(next(v["source"] for v in service["volumes"] if v["target"] == "/models"))
')
mkdir -p -- "$model_dir"
model_file="$model_dir/$filename"

verify() {
    printf '%s  %s\n' "$checksum" "$1" | sha256sum --check --status
}

if [[ ! -f "$model_file" ]] || ! verify "$model_file"; then
    image="ghcr.io/destian1995/mcp-monitoring-awx-model:$tag"
    docker pull "$image"
    id=$(docker create "$image" /unused)
    trap 'docker rm "$id" >/dev/null 2>&1 || true' EXIT
    docker cp "$id:/models/$filename" "$model_file.partial"
    docker rm "$id" >/dev/null
    trap - EXIT
    if ! verify "$model_file.partial"; then
        printf 'Model SHA-256 mismatch.\n' >&2
        exit 1
    fi
    mv -f -- "$model_file.partial" "$model_file"
fi

set_env_value() {
    local key=$1 value=$2
    if grep -q "^${key}=" .env; then
        sed -i "s|^${key}=.*|${key}=${value}|" .env
    else
        printf '\n%s=%s\n' "$key" "$value" >> .env
    fi
}

set_env_value CPU_MODEL_FILE "$filename"
set_env_value CPU_MODEL_ALIAS "$model_alias"
set_env_value CPU_LLM_THREADS 6
set_env_value CPU_LLM_REASONING off
docker compose --profile cpu up -d --force-recreate llm-cpu
printf 'CPU model selected: %s\n' "$model_alias"
