import json
import re
from ollama import Client

MODEL = "qwen3:1.7b"

client = Client(host="http://127.0.0.1:11434")

# Strict allowlist: command IDs mapped to fixed commands.
ALLOWED_COMMANDS = {
    "process_io": "pidstat -d 1 3",
    "kernel_logs": "journalctl -k -n 20 --no-pager",
    "disk_devices": "lsblk -o NAME,SIZE,TYPE,MOUNTPOINTS",
    "cpu_processes": "ps -eo pid,comm,%cpu,%mem --sort=-%cpu",
    "memory_processes": "ps -eo pid,comm,%mem,rss --sort=-%mem",
    "system_load": "uptime",
}


def _strip_think_tags(text):
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()


def _available_followup_ids(diagnostics):
    """Exclude command IDs whose command was already collected initially."""
    executed_cmds = set(diagnostics.get("diagnostics", {}).keys())
    available = []
    for cmd_id, cmd in ALLOWED_COMMANDS.items():
        if any(
            existing == cmd or existing.startswith(f"{cmd} |")
            for existing in executed_cmds
        ):
            continue
        available.append(cmd_id)
    return available


def _build_planner_summary(diagnostics):
    """Build a compact diagnostic summary for the planner prompt."""
    summary = {
        "issue": diagnostics.get("issue", "general"),
        "validated_metrics": diagnostics.get("validated_metrics", {}),
        "verified_evidence": diagnostics.get("verified_evidence", {}),
        "collected_commands": {
            cmd: {"exit_code": data.get("exit_code")}
            for cmd, data in diagnostics.get("diagnostics", {}).items()
        },
    }
    if not summary["validated_metrics"] and not summary["verified_evidence"]:
        summary["diagnostics"] = diagnostics.get("diagnostics", {})
    return summary


def plan_investigation(question, diagnostics):
    """Ask the LLM planner whether up to two additional read-only commands are needed."""
    available_ids = _available_followup_ids(diagnostics)
    if not available_ids:
        return {
            "commands": [],
            "reason": "All allowlisted diagnostic commands were already collected.",
        }

    summary = _build_planner_summary(diagnostics)

    prompt = f"""
You are a Linux troubleshooting investigation planner.

USER QUESTION:
{question}

DIAGNOSTIC SUMMARY:
{json.dumps(summary)}

AVAILABLE COMMAND IDS:
{json.dumps(available_ids)}

Your task:
- Review verified_evidence and validated_metrics first.
- If verified_evidence already shows "no_bottleneck_observed" and the user did not ask about logs, errors, or specific processes, return an empty commands list [].
- Otherwise, select up to TWO useful additional command IDs ONLY from AVAILABLE COMMAND IDS.
- Do not invent command IDs.
- Do not request commands just for routine checks when initial diagnostics are healthy.

Return ONLY valid JSON in this format:

{{
    "commands": [],
    "reason": "Initial diagnostics are sufficient."
}}
"""

    try:
        response = client.chat(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            format="json",
            options={"temperature": 0},
        )
        content = _strip_think_tags(response.message.content or "")
        plan = json.loads(content)

        requested = plan.get("commands", [])
        if not isinstance(requested, list):
            requested = []

        # Validate all selected commands against allowlist.
        approved = []
        for command_id in requested:
            if (
                isinstance(command_id, str)
                and command_id in ALLOWED_COMMANDS
                and command_id in available_ids
                and command_id not in approved
            ):
                approved.append(command_id)

            if len(approved) == 2:
                break

        return {
            "commands": approved,
            "reason": str(plan.get("reason", ""))[:300],
        }

    except (json.JSONDecodeError, TypeError, AttributeError):
        return {
            "commands": [],
            "reason": "AI planner returned an invalid response.",
        }
    except Exception as error:
        return {
            "commands": [],
            "reason": f"AI planner unavailable: {error}",
        }
