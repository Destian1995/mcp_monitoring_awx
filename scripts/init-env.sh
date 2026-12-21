#!/usr/bin/env bash
set -euo pipefail
umask 077

cd -- "$(dirname -- "$0")/.."

if [[ ! -f .env ]]; then
    cp -- .env.example .env
fi
chmod 600 .env

if grep -qx 'WEBUI_SECRET_KEY=' .env; then
    secret=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
    sed -i "s/^WEBUI_SECRET_KEY=$/WEBUI_SECRET_KEY=$secret/" .env
elif ! grep -q '^WEBUI_SECRET_KEY=' .env; then
    printf '\nWEBUI_SECRET_KEY=%s\n' "$(python3 -c 'import secrets; print(secrets.token_hex(32))')" >> .env
fi

mkdir -p -m 755 models certs
printf 'Created or checked .env, models/ and certs/.\n'
