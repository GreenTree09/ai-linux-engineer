import shlex
import time
from getpass import getpass
from pathlib import Path

try:
    import paramiko
except ImportError:  # pragma: no cover - allows offline tests without paramiko
    paramiko = None

from config import get_config

_DEFAULT_SSH = get_config().ssh

# SSH Configuration (populated from centralized config for backward compatibility)
HOST = _DEFAULT_SSH.host
PORT = _DEFAULT_SSH.port
USERNAME = _DEFAULT_SSH.username

KEY_PATH = _DEFAULT_SSH.key_path
KNOWN_HOSTS = _DEFAULT_SSH.known_hosts

# Diagnostic commands (used when running ssh_connector.py standalone)
COMMANDS = [
    "hostname",
    "uptime",
    "free -m",
    "df -h",
    "top -bn1 | head -15",
]


def connect_ssh(
    host=None,
    username=None,
    key_path=None,
    known_hosts=None,
    passphrase=None,
    port=None,
    timeout=None,
    server_config=None,
):
    """Connect to the target host over SSH with strict host-key checking."""
    if paramiko is None:
        raise RuntimeError(
            "paramiko is not installed. Install dependencies with: "
            "pip install -r requirements.txt"
        )

    cfg = get_config().ssh
    if server_config is not None:
        host = host or server_config.host
        port = port or server_config.port
        username = username or server_config.resolved_username(cfg)
        key_path = key_path or server_config.resolved_key_path(cfg)
        known_hosts = known_hosts or server_config.resolved_known_hosts(cfg)
    else:
        host = host or cfg.host
        port = port or cfg.port
        username = username or cfg.username
        key_path = key_path or cfg.key_path
        known_hosts = known_hosts or cfg.known_hosts

    connect_timeout = timeout if timeout is not None else cfg.connect_timeout

    ssh = paramiko.SSHClient()

    # Verify the server against trusted host keys
    ssh.load_system_host_keys()
    if Path(known_hosts).exists():
        ssh.load_host_keys(str(known_hosts))
    ssh.set_missing_host_key_policy(paramiko.RejectPolicy())

    print(f"\nConnecting to {host}:{port} as {username}...")

    connect_kwargs = {
        "hostname": host,
        "port": port,
        "username": username,
        "key_filename": str(key_path),
        "look_for_keys": False,
        "timeout": connect_timeout,
        "auth_timeout": connect_timeout,
    }

    if passphrase is not None:
        ssh.connect(
            **connect_kwargs,
            passphrase=passphrase,
            allow_agent=False,
        )
        return ssh

    # Try SSH agent / unencrypted key first so we don't prompt unnecessarily.
    try:
        ssh.connect(**connect_kwargs, allow_agent=True)
        return ssh
    except paramiko.PasswordRequiredException:
        entered_passphrase = getpass("Enter SSH key passphrase: ")
        ssh.connect(
            **connect_kwargs,
            passphrase=entered_passphrase,
            allow_agent=False,
        )
        return ssh


def run_ssh_command(
    ssh,
    command,
    timeout=None,
    max_output=None,
    force_c_locale=True,
):
    """Execute a command on an open SSH connection with bounded output and timeout."""
    cfg = get_config().ssh
    timeout = timeout if timeout is not None else cfg.command_timeout
    max_output = max_output if max_output is not None else cfg.max_output_bytes
    wrapped_command = (
        f"LC_ALL=C sh -c {shlex.quote(command)}"
        if force_c_locale
        else command
    )

    stdin, stdout, stderr = ssh.exec_command(
        wrapped_command,
        timeout=min(timeout, 15),
    )

    channel = stdout.channel
    deadline = time.monotonic() + timeout
    stdout_chunks = []
    stderr_chunks = []
    stdout_size = 0
    stderr_size = 0
    truncated = False

    while True:
        if channel.recv_ready():
            chunk = channel.recv(4096)
            if stdout_size < max_output:
                stdout_chunks.append(chunk[: max_output - stdout_size])
            else:
                truncated = True
            stdout_size += len(chunk)

        if channel.recv_stderr_ready():
            chunk = channel.recv_stderr(4096)
            if stderr_size < max_output:
                stderr_chunks.append(chunk[: max_output - stderr_size])
            else:
                truncated = True
            stderr_size += len(chunk)

        if channel.exit_status_ready():
            if not channel.recv_ready() and not channel.recv_stderr_ready():
                break

        if time.monotonic() > deadline:
            channel.close()
            return {
                "command": command,
                "output": b"".join(stdout_chunks).decode(errors="replace"),
                "error": (
                    b"".join(stderr_chunks).decode(errors="replace")
                    + f"\nCommand timed out after {timeout}s."
                ).strip(),
                "exit_code": -1,
                "timed_out": True,
                "truncated": truncated,
            }

        time.sleep(0.05)

    exit_code = channel.recv_exit_status()

    return {
        "command": command,
        "output": b"".join(stdout_chunks).decode(errors="replace"),
        "error": b"".join(stderr_chunks).decode(errors="replace"),
        "exit_code": exit_code,
        "timed_out": False,
        "truncated": truncated,
    }


def run_diagnostics(ssh):
    for command in COMMANDS:
        print(f"\n{'=' * 50}")
        print(f"Executing: {command}")
        print("=" * 50)

        result = run_ssh_command(ssh, command, timeout=20)
        print(result["output"])

        if result["error"]:
            print(f"Error: {result['error']}")

        if result["exit_code"] != 0:
            print(f"Command exited with status: {result['exit_code']}")


def main():
    ssh = None

    try:
        ssh = connect_ssh()
        print("\nSSH Connection Successful!")
        run_diagnostics(ssh)
    except Exception as error:
        print(f"\nConnection or execution failed: {error}")
    finally:
        if ssh:
            ssh.close()
            print("\nSSH Connection Closed.")


if __name__ == "__main__":
    main()
