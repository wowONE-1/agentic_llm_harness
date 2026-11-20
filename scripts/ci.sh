#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
python3 -m unittest discover -s tests -v

# Each invocation owns its own tmpfs, containers and internal network.
ci_project="baf-ci-$$"
compose() {
    WORKDIR_MODE=ephemeral docker compose --env-file /dev/null -p "$ci_project" -f compose.yaml "$@"
}
trap 'compose --profile smoke down -v' EXIT
compose up --build --wait smoke
mkdir -p results
smoke_status=0
compose exec -T smoke python -m baf.runner --mode smoke --output /tmp/smoke.jsonl || smoke_status=$?
compose exec -T smoke cat /tmp/smoke.jsonl > results/smoke.jsonl
exit "$smoke_status"
