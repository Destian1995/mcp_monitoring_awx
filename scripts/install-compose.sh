#!/usr/bin/env bash
set -euo pipefail

if docker compose version >/dev/null 2>&1; then
    exit 0
fi

offline=false
if [[ ${1:-} == --offline ]]; then
    offline=true
fi

# Compose v2 with Docker SDK 28.x for compatibility with older Docker Engines.
# Pinned binary digests from the official v2.40.3 release assets.
version=v2.40.3
architecture=$(uname -m)
case "$architecture" in
    x86_64)
        expected_sha256=dba9d98e1ba5bfe11d88c99b9bd32fc4a0624a30fafe68eea34d61a3e42fd372
        ;;
    aarch64|arm64)
        architecture=aarch64
        expected_sha256=d26373b19e89160546d15407516cc59f453030d9bc5b43ba7faf16f7b4980137
        ;;
    *)
        printf 'Install Docker Compose v2 for this architecture: %s\n' "$architecture" >&2
        exit 1
        ;;
esac

if [[ $(uname -s) != Linux ]]; then
    printf 'Automatic Docker Compose plugin installation is supported on Linux.\n' >&2
    exit 1
fi

asset="docker-compose-linux-$architecture"
url="https://github.com/docker/compose/releases/download/$version/$asset"
bundled_file="$(cd -- "$(dirname -- "$0")/.." && pwd -P)/offline/compose/$asset.gz"

if [[ "$offline" == true && -z ${COMPOSE_PLUGIN_FILE:-} && ! -f "$bundled_file" ]]; then
    printf 'Compose is missing in offline mode. Transfer %s (%s) and set COMPOSE_PLUGIN_FILE to its local path.\n' "$asset" "$version" >&2
    exit 1
fi

plugin_dir="${DOCKER_CONFIG:-$HOME/.docker}/cli-plugins"
mkdir -p -- "$plugin_dir"
target="$plugin_dir/docker-compose"
temporary=$(mktemp -- "$plugin_dir/.docker-compose.XXXXXX")
trap 'rm -f -- "$temporary"' EXIT

printf 'Installing Docker Compose %s in %s\n' "$version" "$plugin_dir"
if [[ -n ${COMPOSE_PLUGIN_FILE:-} ]]; then
    cp -- "$COMPOSE_PLUGIN_FILE" "$temporary"
elif [[ -f "$bundled_file" ]]; then
    printf 'Using bundled Compose archive.\n'
    gzip -dc -- "$bundled_file" > "$temporary"
elif command -v curl >/dev/null 2>&1; then
    curl --fail --location --show-error --retry 2 --connect-timeout 15 --max-time 300 \
        --output "$temporary" "$url"
else
    python3 -c 'import shutil, sys, urllib.request; response=urllib.request.urlopen(sys.argv[1], timeout=30); output=open(sys.argv[2], "wb"); shutil.copyfileobj(response, output); output.close(); response.close()' "$url" "$temporary"
fi

actual_sha256=$(sha256sum -- "$temporary" | cut -d ' ' -f 1)
if [[ "$actual_sha256" != "$expected_sha256" ]]; then
    printf 'Docker Compose checksum verification failed. Installation stopped.\n' >&2
    exit 1
fi
chmod 755 -- "$temporary"

backup=""
if [[ -e "$target" || -L "$target" ]]; then
    backup=$(mktemp -- "$plugin_dir/docker-compose.previous.XXXXXX")
    mv -- "$target" "$backup"
fi

mv -- "$temporary" "$target"
if ! docker compose version; then
    rm -f -- "$target"
    if [[ -n "$backup" ]]; then
        mv -- "$backup" "$target"
    fi
    printf 'Docker Compose plugin could not be started.\n' >&2
    exit 1
fi
