import json
from datetime import datetime, timezone

from diagnostic_profiles import DIAGNOSTIC_PROFILES
from ssh_connector import HOST, connect_ssh, run_ssh_command


def collect_diagnostics(issue="general", ssh=None, server=HOST):
    """Collect initial diagnostic command outputs for the selected issue profile."""
    if issue not in DIAGNOSTIC_PROFILES:
        raise ValueError(f"Unknown diagnostic profile: {issue}")

    commands = DIAGNOSTIC_PROFILES[issue]

    results = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "server": server,
        "issue": issue,
        "diagnostics": {},
    }

    owns_ssh = ssh is None

    try:
        if owns_ssh:
            ssh = connect_ssh(host=server)

        print(f"\nSelected diagnostic profile: {issue.upper()}")

        for command in commands:
            print(f"\nExecuting: {command}")
            cmd_result = run_ssh_command(ssh, command, timeout=30)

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
