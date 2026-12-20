def evaluate_disk_evidence(diagnostics):
    """Evaluate disk I/O (and filesystem capacity if available) deterministically."""
    validated = diagnostics.get("validated_metrics", {})

    if validated.get("status") != "success":
        return {
            "status": "insufficient_evidence",
            "root_cause": None,
            "findings": ["Disk metrics could not be validated."],
        }

    samples = validated.get("samples", [])

    if not samples:
        return {
            "status": "insufficient_evidence",
            "root_cause": None,
            "findings": ["No disk interval samples available."],
        }

    # Only evaluate metrics actually collected.
    required_metrics = ["utilization_percent", "read_kbps", "write_kbps"]

    for sample in samples:
        for metric in required_metrics:
            if sample.get(metric) is None:
                return {
                    "status": "insufficient_evidence",
                    "root_cause": None,
                    "findings": [f"Missing required metric: {metric}"],
                }

    findings = []
    status = "no_bottleneck_observed"
    root_cause = None

    active_samples = [
        sample
        for sample in samples
        if (
            sample["utilization_percent"] > 0
            or sample["read_kbps"] > 0
            or sample["write_kbps"] > 0
        )
    ]

    if not active_samples:
        findings.extend(
            [
                "No disk activity was observed during the sampled intervals.",
                "Disk utilization was 0% in all collected interval samples.",
                "Read and write throughput were 0 KB/s.",
                "No disk bottleneck was demonstrated by these measurements.",
                "Intermittent performance problems cannot be ruled out.",
            ]
        )
    else:
        max_util = max(s["utilization_percent"] for s in active_samples)
        latencies = [
            v
            for s in active_samples
            for v in (s.get("read_latency_ms"), s.get("write_latency_ms"))
            if v is not None
        ]
        max_latency = max(latencies) if latencies else 0.0
        queues = [
            s["queue_size"]
            for s in active_samples
            if s.get("queue_size") is not None
        ]
        max_queue = max(queues) if queues else 0.0

        findings.append(
            f"Peak disk utilization observed: {max_util:.1f}% "
            f"(max await: {max_latency:.1f} ms, max queue: {max_queue:.2f})."
        )

        if max_util >= 85.0 or max_latency >= 25.0:
            status = "bottleneck_detected"
            root_cause = "High disk I/O utilization or elevated I/O latency"
            findings.append(
                "Disk subsystem shows signs of saturation or high I/O wait latency."
            )
        else:
            status = "no_bottleneck_observed"
            findings.append(
                "Observed disk I/O utilization and latency are within normal bounds."
            )

    # Also check filesystem capacity when df -h was parsed.
    for mount in validated.get("filesystems", []):
        if not mount["virtual"] and mount["use_percent"] >= 90:
            status = "bottleneck_detected"
            root_cause = root_cause or "Filesystem capacity near exhaustion"
            findings.append(
                f"Filesystem {mount['filesystem']} mounted at {mount['mountpoint']} "
                f"is at {mount['use_percent']}% capacity."
            )

    return {
        "status": status,
        "root_cause": root_cause,
        "findings": findings,
    }


def evaluate_evidence(issue, diagnostics):
    """Produce deterministic, verified findings for any diagnostic profile."""
    if issue == "disk":
        evidence = evaluate_disk_evidence(diagnostics)
        failed = diagnostics.get("validated_metrics", {}).get("failed_commands", [])
        for item in failed:
            evidence["findings"].append(
                f"Command '{item['command']}' failed (exit code {item['exit_code']})."
            )
        return evidence

    validated = diagnostics.get("validated_metrics", {})
    if validated.get("status") != "success":
        return {
            "status": "insufficient_evidence",
            "root_cause": None,
            "findings": ["System metrics could not be parsed from command outputs."],
        }

    findings = []
    bottlenecks = []
    warnings = []

    cpu = validated.get("cpu", {})
    if cpu:
        cores = cpu.get("cpu_cores")
        load_1m = cpu.get("load_1m")
        load_5m = cpu.get("load_5m")
        load_15m = cpu.get("load_15m")
        idle = cpu.get("idle_percent")
        iowait = cpu.get("iowait_percent")

        if load_1m is not None:
            core_note = f" across {cores} CPU core(s)" if cores else ""
            findings.append(
                f"Load average: {load_1m:.2f} (1m), {load_5m:.2f} (5m), "
                f"{load_15m:.2f} (15m){core_note}."
            )
            if cores and load_1m > cores * 1.5:
                bottlenecks.append("CPU load exceeds 1.5x core count")
            elif cores and load_1m > cores:
                warnings.append("1-minute load average exceeds CPU core count")

        if idle is not None:
            busy = round(100.0 - idle, 1)
            iowait_note = f", I/O wait: {iowait:.1f}%" if iowait is not None else ""
            findings.append(
                f"CPU usage: {busy:.1f}% busy ({idle:.1f}% idle{iowait_note})."
            )
            if idle < 10.0:
                bottlenecks.append("CPU saturation (<10% idle)")
            if iowait is not None and iowait >= 20.0:
                bottlenecks.append("High CPU I/O wait (>=20%)")

        vm_rows = cpu.get("vmstat_intervals", [])
        if vm_rows:
            avg_wa = sum(r.get("wa", 0.0) for r in vm_rows) / len(vm_rows)
            avg_id = sum(r.get("id", 0.0) for r in vm_rows) / len(vm_rows)
            findings.append(
                f"vmstat intervals: avg {avg_id:.1f}% idle, {avg_wa:.1f}% iowait."
            )

    mem = validated.get("memory", {})
    if mem:
        avail = mem.get("available_mib")
        total = mem.get("total_mib")
        avail_pct = mem.get("available_percent")
        swap_used = mem.get("swap_used_mib", 0)
        swap_total = mem.get("swap_total_mib", 0)

        if avail is not None and total:
            findings.append(
                f"Memory: {avail} MiB available of {total} MiB total "
                f"({avail_pct:.1f}% free/available)."
            )
            if avail_pct is not None and avail_pct < 10.0:
                bottlenecks.append("Critically low available memory (<10%)")
            elif avail_pct is not None and avail_pct < 20.0:
                warnings.append("Low available memory (<20%)")

        if swap_total:
            swap_pct = mem.get("swap_used_percent", 0.0)
            findings.append(
                f"Swap: {swap_used} MiB used of {swap_total} MiB ({swap_pct:.1f}%)."
            )
            if swap_pct >= 50.0:
                warnings.append("Heavy swap usage (>=50%)")

    mounts = validated.get("filesystems", [])
    real_mounts = [m for m in mounts if not m["virtual"]]
    if real_mounts:
        highest = max(real_mounts, key=lambda m: m["use_percent"])
        findings.append(
            f"Highest non-virtual filesystem usage: {highest['use_percent']}% "
            f"on {highest['mountpoint']} ({highest['filesystem']}, "
            f"{highest['available']} free)."
        )
        for m in real_mounts:
            if m["use_percent"] >= 95:
                bottlenecks.append(
                    f"Filesystem {m['mountpoint']} is critically full ({m['use_percent']}%)"
                )
            elif m["use_percent"] >= 85:
                warnings.append(
                    f"Filesystem {m['mountpoint']} is above 85% ({m['use_percent']}%)"
                )

    for item in validated.get("failed_commands", []):
        findings.append(
            f"Command '{item['command']}' failed (exit code {item['exit_code']})"
            + (f": {item['error']}" if item["error"] else ".")
        )

    if issue == "combined" and validated.get("samples"):
        disk_ev = evaluate_disk_evidence(diagnostics)
        findings.extend(disk_ev.get("findings", []))
        if disk_ev.get("status") == "bottleneck_detected" and disk_ev.get("root_cause"):
            bottlenecks.append(disk_ev["root_cause"])

    if bottlenecks:
        return {
            "status": "bottleneck_detected",
            "root_cause": "; ".join(bottlenecks),
            "findings": findings,
        }

    if warnings:
        return {
            "status": "warning",
            "root_cause": "; ".join(warnings),
            "findings": findings,
        }

    findings.append("No CPU, memory, or filesystem bottleneck was observed.")
    return {
        "status": "no_bottleneck_observed",
        "root_cause": None,
        "findings": findings,
    }
