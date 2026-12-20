import re

DIAGNOSTIC_PROFILES = {
    "cpu": [
        "uptime",
        "top -bn1 | head -20",
        "ps -eo pid,comm,%cpu,%mem --sort=-%cpu | head -15",
        "vmstat 1 3",
        "nproc",
    ],
    "memory": [
        "free -m",
        "vmstat 1 3",
        "ps -eo pid,comm,%mem,rss --sort=-%mem | head -15",
    ],
    "disk": [
        "df -h",
        "lsblk",
        "iostat -x 1 3",
        "vmstat 1 3",
    ],
    "general": [
        "hostname",
        "uptime",
        "free -m",
        "df -h",
        "top -bn1 | head -15",
        "nproc",
    ],
    "combined": [
        "hostname",
        "uptime",
        "nproc",
        "top -bn1 | head -20",
        "free -m",
        "df -h",
        "vmstat 1 3",
        "iostat -x 1 3",
        "ps -eo pid,comm,%cpu,%mem --sort=-%cpu | head -15",
    ],
}


def get_profile_commands(issue, monitoring_config=None):
    """Return commands for a diagnostic profile with configured monitoring intervals."""
    if issue not in DIAGNOSTIC_PROFILES:
        raise ValueError(f"Unknown diagnostic profile: {issue}")

    commands = list(DIAGNOSTIC_PROFILES[issue])
    if monitoring_config is None:
        return commands

    resolved = []
    for cmd in commands:
        if cmd == "vmstat 1 3":
            resolved.append(
                f"vmstat {monitoring_config.vmstat_interval} "
                f"{monitoring_config.vmstat_count}"
            )
        elif cmd == "iostat -x 1 3":
            resolved.append(
                f"iostat -x {monitoring_config.iostat_interval} "
                f"{monitoring_config.iostat_count}"
            )
        else:
            resolved.append(cmd)
    return resolved

_GREETINGS_AND_CHITCHAT = {
    "hi",
    "hii",
    "hello",
    "hey",
    "hola",
    "yo",
    "sup",
    "howdy",
    "good morning",
    "good afternoon",
    "good evening",
    "thanks",
    "thank you",
    "ok",
    "okay",
    "bye",
    "goodbye",
    "help",
    "who are you",
    "what can you do",
}

_TROUBLESHOOTING_HINTS = {
    "cpu",
    "processor",
    "load",
    "memory",
    "ram",
    "swap",
    "oom",
    "disk",
    "storage",
    "i/o",
    "io",
    "iops",
    "iowait",
    "filesystem",
    "space",
    "mount",
    "df",
    "slow",
    "hang",
    "hanging",
    "freeze",
    "lag",
    "latency",
    "bottleneck",
    "error",
    "errors",
    "fail",
    "failed",
    "crash",
    "crashed",
    "restart",
    "service",
    "systemd",
    "process",
    "processes",
    "kernel",
    "log",
    "logs",
    "network",
    "dns",
    "port",
    "server",
    "system",
    "linux",
    "machine",
    "host",
    "health",
    "status",
    "check",
    "inspect",
    "analyze",
    "analyse",
    "diagnose",
    "troubleshoot",
    "investigate",
    "usage",
    "utilization",
    "full",
    "high",
    "spike",
    "uptime",
    "why",
    "what",
    "how",
}


def is_troubleshooting_question(question):
    """Return True if the input looks like a server check or troubleshooting query."""
    cleaned = re.sub(r"[^\w\s/-]", " ", question.lower()).strip()
    if not cleaned:
        return False

    normalized = " ".join(cleaned.split())
    if normalized in _GREETINGS_AND_CHITCHAT:
        return False

    words = set(normalized.split())
    if words & _TROUBLESHOOTING_HINTS:
        return True

    # Reject short conversational inputs (e.g. "hi there", "good day") that
    # contain no troubleshooting or system keywords.
    if len(words) <= 3:
        return False

    return True


def detect_issue(question):
    """Classify a troubleshooting question into a diagnostic profile."""
    question_lower = question.lower()

    has_disk = any(
        word in question_lower
        for word in [
            "disk",
            "storage",
            "i/o",
            "iops",
            "iowait",
            "io wait",
            "filesystem",
            "disk space",
            "mount",
        ]
    )
    has_memory = any(
        word in question_lower
        for word in ["memory", "ram", "swap", "oom", "out of memory"]
    )
    has_cpu = any(
        word in question_lower
        for word in ["cpu", "processor", "load average", "high load", "load"]
    )

    if "combined" in question_lower or (
        sum([has_disk, has_memory, has_cpu]) >= 2
    ):
        return "combined"

    if has_disk:
        return "disk"

    if has_memory:
        return "memory"

    if has_cpu:
        return "cpu"

    return "general"
