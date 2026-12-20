import json
from datetime import datetime, timezone

from config import get_config
from diagnostic_profiles import DIAGNOSTIC_PROFILES, get_profile_commands
from ssh_connector import HOST, connect_ssh, run_ssh_command


def collect_diagnostics(
    issue="general",
    ssh=None,
    server=None,
    server_config=None,
):
    """Collect initial diagnostic command outputs for the selected issue profile."""
    if issue not in DIAGNOSTIC_PROFILES:
        raise ValueError(f"Unknown diagnostic profile: {issue}")

    cfg = get_config()
    commands = get_profile_commands(issue, cfg.monitoring)

    target_host = (
        server_config.host
        if server_config is not None
        else (server or cfg.ssh.host or HOST)
    )
    server_name = server_config.name if server_config is not None else target_host

    results = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "server": target_host,
        "server_name": server_name,
        "issue": issue,
        "diagnostics": {},
    }

    owns_ssh = ssh is None

    try:
        if owns_ssh:
            ssh = connect_ssh(host=target_host, server_config=server_config)

        print(f"\nSelected diagnostic profile: {issue.upper()} (target: {server_name})")

        for command in commands:
            print(f"\nExecuting: {command}")
            cmd_result = run_ssh_command(
                ssh, command, timeout=cfg.ssh.command_timeout
            )

            results["diagnostics"][command] = {
                "output": cmd_result["output"],
                "error": cmd_result["error"],
                "exit_code": cmd_result["exit_code"],
            }

            if cmd_result["exit_code"] != 0:
                print(
                    f"  [WARN] Command exited with status "
                    f"{cmd_result['exit_code']}"
                )

    finally:
        if owns_ssh and ssh is not None:
            ssh.close()

    return results


if __name__ == "__main__":
    diagnostics = collect_diagnostics("general")

    with open("diagnostics.json", "w") as file:
        json.dump(diagnostics, file, indent=4)

    print("\nDiagnostics saved successfully!")
