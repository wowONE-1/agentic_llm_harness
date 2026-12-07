#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
workspace="$PWD"
scratch="$(mktemp -d)"
test_user="$(id -un)"
sshd_port=22226
reverse_port=22227
gateway_port=22228
sftp_port=22229
local_port=22230
cleanup() {
    if [ -s "$scratch/sshd.pid" ]; then
        sudo -n kill "$(cat "$scratch/sshd.pid")" || true
    fi
    rm -rf -- "$scratch"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
umask 077
for key in sshd_host ssh_client sftp_host sftp_client; do
    ssh-keygen -q -t ed25519 -N '' -f "$scratch/$key"
done
{
    printf 'baf-ci '
    cat "$scratch/sshd_host.pub"
} > "$scratch/ssh_known_hosts"
{
    printf '[127.0.0.1]:%s ' "$reverse_port"
    cat "$scratch/sftp_host.pub"
} > "$scratch/sftp_known_hosts"
cat > "$scratch/sshd_config" <<EOF
Port $sshd_port
ListenAddress 127.0.0.1
HostKey $scratch/sshd_host
PidFile $scratch/sshd.pid
AuthorizedKeysFile $scratch/ssh_client.pub
AuthenticationMethods publickey
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
AllowUsers $test_user
StrictModes no
UsePAM yes
AllowTcpForwarding yes
AllowAgentForwarding no
PermitOpen 127.0.0.1:$gateway_port
PermitListen 127.0.0.1:$reverse_port
PermitTTY no
PermitUserEnvironment no
EOF
cat > "$scratch/ssh_config" <<EOF
Host baf-ci
    HostName 127.0.0.1
    Port $sshd_port
    User $test_user
    IdentityFile $scratch/ssh_client
    IdentitiesOnly yes
    UserKnownHostsFile $scratch/ssh_known_hosts
    GlobalKnownHostsFile /dev/null
    HostKeyAlias baf-ci
    StrictHostKeyChecking yes
    BatchMode yes
EOF
sudo -n install -d -m 0755 /run/sshd
sudo -n /usr/sbin/sshd -f "$scratch/sshd_config" -E "$scratch/sshd.log"
if ! ssh -F "$scratch/ssh_config" baf-ci true; then
    sudo -n cat "$scratch/sshd.log" >&2
    exit 1
fi
python3 -m tests.infra.mount_demo --drop-ssh --ssh-host baf-ci --server-dir "$workspace" \
    --ssh-config "$scratch/ssh_config" --authorized-keys "$scratch/sftp_client.pub" \
    --sftp-identity "$scratch/sftp_client" --sftp-host-key "$scratch/sftp_host" \
    --sftp-known-hosts "$scratch/sftp_known_hosts" --reverse-port "$reverse_port" \
    --gateway-port "$gateway_port" --sftp-port "$sftp_port" --local-port "$local_port"
project="agent-mount-$(id -u)-$gateway_port"
if docker info >/dev/null 2>&1; then
    remains="$(docker ps -aq --filter "label=com.docker.compose.project=$project")"
else
    remains="$(sudo -n docker ps -aq --filter "label=com.docker.compose.project=$project")"
fi
[ -z "$remains" ]
