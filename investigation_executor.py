from config import get_config
from investigation_planner import ALLOWED_COMMANDS
from ssh_connector import connect_ssh, run_ssh_command


def _resolve_followup_command(command_id):
    command = ALLOWED_COMMANDS[command_id]
    mon_cfg = get_config().monitoring
    if command_id == "process_io":
        return f"pidstat -d {mon_cfg.pidstat_interval} {mon_cfg.pidstat_count}"
    return command


def execute_investigation(command_ids, ssh=None, server_config=None):
    """Execute up to two allowlisted follow-up diagnostic commands."""
    results = {}
    owns_ssh = ssh is None
    ssh_cfg = get_config().ssh

    try:
        if owns_ssh:
            ssh = connect_ssh(server_config=server_config)

        # Enforce a maximum of two approved commands
        for command_id in command_ids[:2]:
            if command_id not in ALLOWED_COMMANDS:
                print(f"Rejected unknown command ID: {command_id}")
                continue

            command = _resolve_followup_command(command_id)
            print(f"\nExecuting: {command}")

            cmd_result = run_ssh_command(
                ssh,
                command,
                timeout=ssh_cfg.command_timeout,
                max_output=ssh_cfg.max_output_bytes,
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
