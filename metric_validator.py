import re

_VIRTUAL_FS_NAMES = {
    "none",
    "tmpfs",
    "devtmpfs",
    "udev",
    "rootfs",
    "cgmfs",
    "efivarfs",
}


def _find_command_entry(diagnostics, prefix):
    """Look up a command entry in diagnostics['diagnostics'] by exact or prefix match."""
    diag_map = diagnostics.get("diagnostics", {})
    if prefix in diag_map:
        return diag_map[prefix]
    for cmd, entry in diag_map.items():
        if cmd.startswith(prefix):
            return entry
    return None


def validate_disk_metrics(diagnostics):
    """Parse and validate interval disk metrics from `iostat -x`."""
    disk_data = _find_command_entry(diagnostics, "iostat -x") or {}

    if disk_data.get("exit_code") != 0:
        return {"error": "iostat command failed"}

    output = disk_data.get("output", "")

    if not output.strip():
        return {"error": "No iostat output available"}

    samples = []
    current_headers = None
    current_devices = []

    for line in output.splitlines():
        columns = line.split()

        if not columns:
            continue

        if columns[0] == "Device":
            if current_headers is not None:
                samples.append(current_devices)

            current_headers = columns
            current_devices = []
            continue

        if current_headers is None:
            continue

        if len(columns) != len(current_headers):
            continue

        try:
            device = {"device": columns[0]}

            for header, value in zip(current_headers[1:], columns[1:]):
                device[header] = float(value)

            current_devices.append(device)

        except ValueError:
            continue

    if current_headers is not None:
        samples.append(current_devices)

    # Ignore first report: since-boot averages
    interval_samples = samples[1:]

    if not interval_samples:
        return {"error": "No interval samples available"}

    results = []

    for sample_number, sample in enumerate(interval_samples, start=1):
        for device in sample:
            queue_size = (
                device.get("aqu-sz")
                if "aqu-sz" in device
                else device.get("avgqu-sz")
            )
            results.append(
                {
                    "sample": sample_number,
                    "device": device["device"],
                    "utilization_percent": device.get("%util"),
                    "read_latency_ms": device.get("r_await"),
                    "write_latency_ms": device.get("w_await"),
                    "read_kbps": device.get("rkB/s"),
                    "write_kbps": device.get("wkB/s"),
                    "queue_size": queue_size,
                }
            )

    return {
        "status": "success",
        "samples": results,
    }


def validate_cpu_metrics(diagnostics):
    """Parse CPU, load average, and vmstat metrics deterministically."""
    result = {}

    nproc_entry = _find_command_entry(diagnostics, "nproc")
    if nproc_entry and nproc_entry.get("exit_code") == 0:
        try:
            result["cpu_cores"] = int(nproc_entry.get("output", "").strip())
        except ValueError:
            pass

    uptime_entry = _find_command_entry(diagnostics, "uptime")
    top_entry = _find_command_entry(diagnostics, "top -bn1")

    load_source = ""
    if uptime_entry and uptime_entry.get("exit_code") == 0:
        load_source = uptime_entry.get("output", "")
    elif top_entry and top_entry.get("exit_code") == 0:
        load_source = top_entry.get("output", "")

    load_match = re.search(
        r"load average[s]?:\s*([0-9.]+),\s*([0-9.]+),\s*([0-9.]+)",
        load_source,
    )
    if load_match:
        result["load_1m"] = float(load_match.group(1))
        result["load_5m"] = float(load_match.group(2))
        result["load_15m"] = float(load_match.group(3))

    if top_entry and top_entry.get("exit_code") == 0:
        for line in top_entry.get("output", "").splitlines():
            if "%Cpu" in line or "Cpu(s)" in line:
                for key, label in [
                    ("user_percent", "us"),
                    ("system_percent", "sy"),
                    ("idle_percent", "id"),
                    ("iowait_percent", "wa"),
                ]:
                    match = re.search(rf"([0-9.]+)\s*%?\s*{label}\b", line)
                    if match:
                        result[key] = float(match.group(1))
                break

    vmstat_entry = _find_command_entry(diagnostics, "vmstat")
    if vmstat_entry and vmstat_entry.get("exit_code") == 0:
        headers = None
        rows = []
        for line in vmstat_entry.get("output", "").splitlines():
            cols = line.split()
            if not cols:
                continue
            if "id" in cols and "us" in cols and "r" in cols:
                headers = cols
                continue
            if headers and len(cols) == len(headers):
                try:
                    rows.append(dict(zip(headers, [float(v) for v in cols])))
                except ValueError:
                    continue

        # Skip first row (since-boot averages) when interval rows exist.
        interval_rows = rows[1:] if len(rows) > 1 else []
        if interval_rows:
            result["vmstat_intervals"] = interval_rows

    if not result:
        return {"status": "unavailable"}

    result["status"] = "success"
    return result


def validate_memory_metrics(diagnostics):
    """Parse memory and swap figures from `free -m`."""
    free_entry = _find_command_entry(diagnostics, "free -m")
    if not free_entry or free_entry.get("exit_code") != 0:
        return {"status": "unavailable"}

    mem_data = {}
    for line in free_entry.get("output", "").splitlines():
        cols = line.split()
        if not cols:
            continue
        if cols[0] == "Mem:" and len(cols) >= 4:
            try:
                total = int(cols[1])
                used = int(cols[2])
                free = int(cols[3])
                available = int(cols[6]) if len(cols) >= 7 else free
                mem_data.update(
                    {
                        "total_mib": total,
                        "used_mib": used,
                        "free_mib": free,
                        "available_mib": available,
                        "available_percent": round((available / total) * 100, 1)
                        if total > 0
                        else None,
                        "used_percent": round(((total - available) / total) * 100, 1)
                        if total > 0
                        else None,
                    }
                )
            except ValueError:
                continue
        elif cols[0] == "Swap:" and len(cols) >= 4:
            try:
                swap_total = int(cols[1])
                swap_used = int(cols[2])
                swap_free = int(cols[3])
                mem_data.update(
                    {
                        "swap_total_mib": swap_total,
                        "swap_used_mib": swap_used,
                        "swap_free_mib": swap_free,
                        "swap_used_percent": round((swap_used / swap_total) * 100, 1)
                        if swap_total > 0
                        else 0.0,
                    }
                )
            except ValueError:
                continue

    if "total_mib" not in mem_data:
        return {"status": "unavailable"}

    mem_data["status"] = "success"
    return mem_data


def validate_filesystem_metrics(diagnostics):
    """Parse mounted filesystem usage from `df -h`."""
    df_entry = _find_command_entry(diagnostics, "df -h")
    if not df_entry or df_entry.get("exit_code") != 0:
        return {"status": "unavailable"}

    mounts = []
    lines = df_entry.get("output", "").splitlines()
    pending_fs = None

    for line in lines:
        cols = line.split()
        if not cols or cols[0] == "Filesystem":
            continue

        if len(cols) == 1:
            pending_fs = cols[0]
            continue

        if pending_fs is not None:
            cols = [pending_fs] + cols
            pending_fs = None

        if len(cols) < 6:
            continue

        use_str = cols[-2]
        if not use_str.endswith("%"):
            continue

        try:
            use_percent = int(use_str[:-1])
        except ValueError:
            continue

        fs_name = cols[0]
        mountpoint = cols[-1]
        is_virtual = fs_name in _VIRTUAL_FS_NAMES or fs_name.startswith("none")

        mounts.append(
            {
                "filesystem": fs_name,
                "size": cols[-5],
                "used": cols[-4],
                "available": cols[-3],
                "use_percent": use_percent,
                "mountpoint": mountpoint,
                "virtual": is_virtual,
            }
        )

    if not mounts:
        return {"status": "unavailable"}

    return {
        "status": "success",
        "mounts": mounts,
    }


def collect_failed_commands(diagnostics):
    """List any diagnostic or follow-up commands that returned non-zero exit codes."""
    failed = []

    for cmd, entry in diagnostics.get("diagnostics", {}).items():
        if entry.get("exit_code", 0) != 0:
            failed.append(
                {
                    "command": cmd,
                    "exit_code": entry.get("exit_code"),
                    "error": (entry.get("error") or "").strip(),
                }
            )

    for cmd_id, entry in diagnostics.get("additional_investigation", {}).items():
        if entry.get("exit_code", 0) != 0:
            failed.append(
                {
                    "command": entry.get("command", cmd_id),
                    "exit_code": entry.get("exit_code"),
                    "error": (entry.get("error") or "").strip(),
                }
            )

    return failed


def validate_diagnostics(issue, diagnostics):
    """Run all applicable deterministic metric validators for a diagnostic profile."""
    validated = {
        "profile": issue,
        "failed_commands": collect_failed_commands(diagnostics),
    }

    if issue == "disk":
        disk_result = validate_disk_metrics(diagnostics)
        validated.update(disk_result)
        fs_result = validate_filesystem_metrics(diagnostics)
        if fs_result.get("status") == "success":
            validated["filesystems"] = fs_result["mounts"]
        cpu_result = validate_cpu_metrics(diagnostics)
        if cpu_result.get("status") == "success":
            validated["cpu"] = cpu_result
        return validated

    cpu_result = validate_cpu_metrics(diagnostics)
    if cpu_result.get("status") == "success":
        validated["cpu"] = cpu_result

    mem_result = validate_memory_metrics(diagnostics)
    if mem_result.get("status") == "success":
        validated["memory"] = mem_result

    fs_result = validate_filesystem_metrics(diagnostics)
    if fs_result.get("status") == "success":
        validated["filesystems"] = fs_result["mounts"]

    if issue == "combined":
        disk_result = validate_disk_metrics(diagnostics)
        if disk_result.get("status") == "success":
            validated["samples"] = disk_result["samples"]

    has_any_metrics = any(
        k in validated for k in ("cpu", "memory", "filesystems", "samples")
    )
    validated["status"] = "success" if has_any_metrics else "unavailable"
    return validated
