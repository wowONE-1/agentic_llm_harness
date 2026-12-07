#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
if [ "$#" -lt 2 ]; then
    printf 'Usage: sh scripts/quality.sh MODEL OUTPUT [runner options]\n' >&2
    exit 2
fi
LLM_MODEL="$1"
output="$2"
shift 2
LLM_BACKEND=openrouter
WORKDIR_MODE=ephemeral
GATEWAY_PORT="${BAF_GATEWAY_PORT:-18095}"
MEMORY_TURNS=2
MAX_STEPS=8
SYSTEM_SUFFIX=
export LLM_MODEL LLM_BACKEND WORKDIR_MODE GATEWAY_PORT MEMORY_TURNS MAX_STEPS SYSTEM_SUFFIX

project="baf-quality-$$"
compose() {
    docker compose --env-file .env -p "$project" "$@"
}
trap 'compose down -v --rmi local' EXIT
mkdir -p "$(dirname "$output")"
compose up --build --wait gateway
compose exec -T gateway python -m baf.runner --mode quality --repeat 3 \
    --output /tmp/quality.jsonl "$@" > "$output"
