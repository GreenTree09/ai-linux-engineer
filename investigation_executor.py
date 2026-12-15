from investigation_planner import ALLOWED_COMMANDS
from ssh_connector import connect_ssh, run_ssh_command


def execute_investigation(command_ids, ssh=None):
    """Execute up to two allowlisted follow-up diagnostic commands."""
    results = {}
    owns_ssh = ssh is None

    try:
        if owns_ssh:
            ssh = connect_ssh()

        # Enforce a maximum of two approved commands
        for command_id in command_ids[:2]:
            if command_id not in ALLOWED_COMMANDS:
                print(f"Rejected unknown command ID: {command_id}")
                continue

            command = ALLOWED_COMMANDS[command_id]
            print(f"\nExecuting: {command}")

            cmd_result = run_ssh_command(
                ssh,
                command,
                timeout=20,
                max_output=65536,
            )

            if cmd_result["exit_code"] != 0:
                print(
                    f"  [WARN] Command exited with status "
                    f"{cmd_result['exit_code']}"
                )

            results[command_id] = {
                "command": command,
                "output": cmd_result["output"],
                "error": cmd_result["error"],
                "exit_code": cmd_result["exit_code"],
            }

    finally:
        if owns_ssh and ssh is not None:
            ssh.close()

    return results
