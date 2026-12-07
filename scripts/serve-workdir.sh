#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
mode="${1:?expected ro or rw}"
sftp_port="${2:?expected SFTP port}"
GATEWAY_PORT="${3:?expected gateway port}"
identity="${4:-$HOME/.ssh/cp2-files}"
sftp_known_hosts="${5:-}"
case "$mode" in
    ro) extra=-oro ;;
    rw) extra= ;;
    *) exit 2 ;;
esac
case "$sftp_port:$GATEWAY_PORT" in *[!0-9:]*) exit 2 ;; esac
lock_dir="${XDG_RUNTIME_DIR:-$HOME/.cache}/agent-runtime"
mkdir -p "$lock_dir"
exec 9>"$lock_dir/gateway-$GATEWAY_PORT.lock"
if ! flock -w 25 9; then
    echo "Предыдущий проект ещё освобождает порт $GATEWAY_PORT" >&2
    exit 1
fi

CLIENT_MOUNT="$lock_dir/work-$GATEWAY_PORT"
WORKDIR_MODE=client
export WORKDIR_MODE CLIENT_MOUNT GATEWAY_PORT
project="agent-mount-$(id -u)-$GATEWAY_PORT"
started=no
direct_docker=no
if docker info >/dev/null 2>&1; then
    direct_docker=yes
fi
compose() {
    if [ "$direct_docker" = no ]; then
        sudo -n env WORKDIR_MODE="$WORKDIR_MODE" CLIENT_MOUNT="$CLIENT_MOUNT" \
            GATEWAY_PORT="$GATEWAY_PORT" docker compose -p "$project" "$@"
    else
        docker compose -p "$project" "$@"
    fi
}
compose down -t 2 -v --rmi local </dev/null >&2
fusermount3 -uz "$CLIENT_MOUNT" 2>/dev/null || true
mkdir -p "$CLIENT_MOUNT"
cleanup() {
    trap '' HUP INT TERM PIPE
    if [ "$started" = yes ]; then
        compose down -t 2 -v --rmi local </dev/null >/dev/null 2>&1 || true
    fi
    fusermount3 -uz "$CLIENT_MOUNT" 2>/dev/null || true
    rmdir "$CLIENT_MOUNT"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

set -- demo@127.0.0.1:/ "$CLIENT_MOUNT" -p "$sftp_port" \
    -o "IdentityFile=$identity,IdentitiesOnly=yes,BatchMode=yes,StrictHostKeyChecking=yes" \
    -o allow_other,default_permissions,uid=10001,gid=10001,umask=0077 \
    -o ServerAliveInterval=3,ServerAliveCountMax=2,ConnectTimeout=5 \
    -o dir_cache=no,direct_io,attr_timeout=0,entry_timeout=0,sshfs_sync $extra
if [ -n "$sftp_known_hosts" ]; then
    set -- "$@" -o "UserKnownHostsFile=$sftp_known_hosts" -o GlobalKnownHostsFile=/dev/null
fi
sshfs "$@" 9>&-
findmnt --mountpoint "$CLIENT_MOUNT" --types fuse.sshfs >/dev/null
started=yes
compose up --build --wait --wait-timeout 45 >&2
printf 'READY\n'
python3 -c 'import os, select
while select.select([0], [], [], 8)[0] and os.read(0, 4096):
    pass'
