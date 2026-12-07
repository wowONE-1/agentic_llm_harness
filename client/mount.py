"""Export a local folder through the SSHFS setup used by the desktop and CLI."""
from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import select
import shlex
import socket
import subprocess
import threading
import time

PROTECTED = (".git", ".runtime", ".env")


def stop(process, close_stdin=False):
    if close_stdin:
        try:
            process.stdin.close()
        except BrokenPipeError:
            pass
    elif process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=20 if close_stdin else 3)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
    if process.stdout is not None:
        process.stdout.close()


def keep_mount_alive(tunnel, finished):
    while not finished.is_set():
        try:
            tunnel.stdin.write(b"\n")
            tunnel.stdin.flush()
        except OSError:
            return
        if finished.wait(2):
            return


@contextmanager
def mounted(folder, target, server_dir, authorized_keys, *, rw=False, identity=None,
            local_port=18080, gateway_port=8000, sftp_port=2022, reverse_port=22022,
            sftp_identity=None, ssh_config=None, sftp_host_key=None, sftp_known_hosts=None):
    folder = Path(folder).expanduser().resolve(strict=True)
    keys = Path(authorized_keys).expanduser().resolve(strict=True)
    if not folder.is_dir() or not keys.is_file():
        raise ValueError("Укажи рабочую папку и файл публичного SFTP-ключа")
    if keys.is_relative_to(folder):
        raise ValueError("Храни ключи вне рабочей папки")
    if rw:
        # VFS filters hide names in listings. Use a separate export for writes.
        def fail(error):
            raise error
        for directory, dirs, files in os.walk(folder, onerror=fail):
            for name in dirs + files:
                if name.casefold() in PROTECTED:
                    path = (Path(directory) / name).relative_to(folder)
                    raise ValueError(f"В папке есть {path}. Выбери RO или отдельную папку для RW.")
    for port in (local_port, gateway_port, sftp_port, reverse_port):
        if not 1 <= port <= 65535:
            raise ValueError("Порт должен быть от 1 до 65535")
    if local_port == sftp_port:
        raise ValueError("Локальные порты для HTTP и SFTP должны различаться")
    for port in (local_port, sftp_port):
        with socket.socket() as check:
            check.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            check.bind(("127.0.0.1", port))
    command = ["rclone", "--config", "/dev/null", "serve", "sftp", str(folder),
               "--authorized-keys", str(keys), "--addr", f"127.0.0.1:{sftp_port}",
               "--dir-cache-time", "0s", "--poll-interval", "0", "--vfs-cache-mode", "off",
               "--ignore-case"]
    for name in PROTECTED:
        command.extend(["--exclude", name, "--exclude", f"{name}/**"])
    if not rw:
        command.append("--read-only")
    if sftp_host_key:
        command.extend(["--key", str(Path(sftp_host_key).expanduser().resolve(strict=True))])
    remote = ["sh", f"{server_dir.rstrip('/')}/scripts/serve-workdir.sh", "rw" if rw else "ro",
              str(reverse_port), str(gateway_port)]
    if sftp_identity or sftp_known_hosts:
        remote.append(sftp_identity or "")
    if sftp_known_hosts:
        remote.append(sftp_known_hosts)
    ssh = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
           "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=3",
           "-o", "ServerAliveCountMax=2", "-o", "ConnectTimeout=5",
           "-L", f"127.0.0.1:{local_port}:127.0.0.1:{gateway_port}",
           "-R", f"127.0.0.1:{reverse_port}:127.0.0.1:{sftp_port}"]
    if identity:
        ssh.extend(["-i", str(Path(identity).expanduser()), "-o", "IdentitiesOnly=yes"])
    if ssh_config:
        ssh.extend(["-F", str(Path(ssh_config).expanduser().resolve(strict=True))])
    with ExitStack() as stack:
        export = subprocess.Popen(command, stdin=subprocess.DEVNULL, start_new_session=True)
        stack.callback(stop, export)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if export.poll() is not None:
                raise RuntimeError("rclone завершился до запуска экспорта")
            try:
                with socket.create_connection(("127.0.0.1", sftp_port), timeout=.2):
                    break
            except OSError:
                time.sleep(.1)
        else:
            raise TimeoutError("rclone не открыл SFTP-порт")
        if export.poll() is not None:
            raise RuntimeError("rclone завершился до запуска туннеля")
        tunnel = subprocess.Popen(ssh + ["--", target, shlex.join(remote)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, start_new_session=True)
        stack.callback(stop, tunnel, close_stdin=True)
        if not select.select([tunnel.stdout], [], [], 120)[0]:
            raise TimeoutError("Сервер не подтвердил готовность монтирования")
        if tunnel.stdout.readline() != b"READY\n":
            raise RuntimeError("Сервер не смонтировал папку, смотри вывод SSH")
        if export.poll() is not None:
            raise RuntimeError("rclone завершился во время монтирования")
        finished = threading.Event()
        heartbeat = threading.Thread(target=keep_mount_alive, args=(tunnel, finished), daemon=True)
        heartbeat.start()
        stack.callback(heartbeat.join, 3)
        stack.callback(finished.set)
        yield f"http://127.0.0.1:{local_port}", export, tunnel
