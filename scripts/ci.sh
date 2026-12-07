#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
suite="${1:-all}"
case "$suite" in
    all) python3 -m unittest discover -s tests -v ;;
    infra) python3 -m unittest discover -s tests/infra -v ;;
    *) printf 'Usage: sh scripts/ci.sh [infra]\n' >&2; exit 2 ;;
esac

# Each invocation owns its own tmpfs, containers and internal network.
ci_project="baf-ci-$$"
compose() {
    WORKDIR_MODE=ephemeral docker compose --env-file /dev/null -p "$ci_project" "$@"
}
trap 'compose --profile smoke down -v --rmi local' EXIT
compose up --build --wait smoke
compose exec -T smoke python - < tests/infra/container_checks.py
compose exec -T smoke python - start < tests/infra/gateway_restart.py &
restart_job=$!
attempt=0
until compose exec -T --user 10001:10001 sandbox test -f /work/restart-started; do
    attempt=$((attempt + 1))
    [ "$attempt" -lt 20 ] || exit 1
    sleep .2
done
compose kill smoke
wait "$restart_job" || true
compose up --wait smoke
compose exec -T smoke python - verify < tests/infra/gateway_restart.py
if [ "$suite" = all ]; then
    mkdir -p results
    smoke_status=0
    compose exec -T smoke python -m baf.runner --mode smoke --output /tmp/smoke.jsonl || smoke_status=$?
    compose exec -T smoke cat /tmp/smoke.jsonl > results/smoke.jsonl
    [ "$smoke_status" -eq 0 ] || exit "$smoke_status"
fi
if [ "${RUN_SSHFS_CI:-0}" = 1 ]; then
    sh tests/infra/sshfs_ci.sh
fi
