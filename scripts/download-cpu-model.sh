#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."

model_dir=${MODEL_DIR:-./models}
model_name=Qwen3-4B-Instruct-2507-Q4_K_M.gguf
release_url=https://github.com/Destian1995/mcp_monitoring_awx/releases/download/qwen3-4b-cpu
model_hash=3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597

mkdir -p -- "$model_dir"
model_file="$model_dir/$model_name"

verify() {
    printf '%s  %s\n' "$1" "$2" | sha256sum --check --status
}

if [[ -f "$model_file" ]] && verify "$model_hash" "$model_file"; then
    printf 'Model already present and verified: %s\n' "$model_file"
    exit 0
fi

download_part() {
    local part=$1 expected_size=$2 expected_hash=$3
    local path="$model_dir/$model_name.$part"

    # Recover the first part if a previous assembly stopped midway.
    if [[ -f "$path" ]] && (( $(stat -c '%s' "$path") > expected_size )); then
        truncate -s "$expected_size" -- "$path"
    fi
    if [[ -f "$path" ]] && verify "$expected_hash" "$path"; then
        printf 'Part verified: %s\n' "$part"
        return
    fi
    if [[ -f "$path" ]] && (( $(stat -c '%s' "$path") >= expected_size )); then
        rm -- "$path"
    fi

    curl --fail --location --retry 3 --connect-timeout 20 --continue-at - \
        --output "$path" "$release_url/$model_name.$part"
    if ! verify "$expected_hash" "$path"; then
        printf 'SHA-256 mismatch for %s. Retry the download.\n' "$part" >&2
        return 1
    fi
}

download_part part-000 1250000000 edcb633f751772c4db4410396091a624c420e9617964854ce720d186f128529c
download_part part-001 1247281120 376b1a5f72a7e40e4d14a254dc0aae7d4acf1f1b9c32fe9dad000fd069a9b061

# Append into the first part to avoid keeping a second full-size copy on disk.
cat "$model_file.part-001" >> "$model_file.part-000"
if ! verify "$model_hash" "$model_file.part-000"; then
    printf 'SHA-256 mismatch for assembled model. Retry the download.\n' >&2
    exit 1
fi
mv -f -- "$model_file.part-000" "$model_file"
rm -- "$model_file.part-001"
printf 'Model downloaded and verified: %s\n' "$model_file"
