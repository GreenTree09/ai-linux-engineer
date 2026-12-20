import shlex
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from ai_analyzer import analyze_server
from config import AppConfig, ServerConfig, get_config
from diagnostic_collector import collect_diagnostics
from evidence_engine import evaluate_evidence
from metric_validator import validate_diagnostics
from report_validator import validate_ai_report
from ssh_connector import connect_ssh, run_ssh_command


class FaultInjectionError(RuntimeError):
    """Raised when fault injection is unauthorized, misconfigured, or fails."""


SCENARIO_TO_PROFILE = {
    "cpu": "cpu",
    "memory": "memory",
    "disk_io": "disk",
    "disk_space": "disk",
    "combined": "combined",
}

SCENARIO_QUESTIONS = {
    "cpu": "Why is CPU usage high?",
    "memory": "Is the server running low on memory?",
    "disk_io": "Why is disk I/O slow?",
    "disk_space": "Is the server running out of disk space?",
    "combined": "Analyze combined CPU, memory, and disk performance.",
}


@dataclass
class FaultSpec:
    scenario: str
    duration_seconds: int = 15
    cpu_workers: int = 2
    cpu_load_percent: int = 90
    vm_workers: int = 1
    vm_bytes_percent: int = 60
    fio_size_mb: int = 128
    disk_space_mb: int = 256
    work_dir: str = "/tmp/ai_linux_engineer_faults"
    extra_tags: Dict[str, Any] = field(default_factory=dict)


def authorize_fault_injection(
    server_config: ServerConfig,
    config: Optional[AppConfig] = None,
    explicit_enable: bool = False,
) -> None:
    """Enforce that fault injection is enabled and targeting an authorized test host."""
    cfg = config or get_config()
    fi_cfg = cfg.fault_injection

    if not (fi_cfg.enabled or explicit_enable):
        raise FaultInjectionError(
            "Fault injection is disabled by default. Enable it via "
            "FAULT_INJECTION_ENABLED=true, config.json, or --enable-fault-injection."
        )

    env_name = (server_config.environment or "").strip().lower()
    allowed_envs = {e.strip().lower() for e in fi_cfg.authorized_environments}

    if env_name not in allowed_envs:
        raise FaultInjectionError(
            f"Server '{server_config.name}' is in environment '{env_name}', "
            f"which is not in authorized_environments ({sorted(allowed_envs)})."
        )

    if not server_config.allow_fault_injection:
        raise FaultInjectionError(
            f"Server '{server_config.name}' does not have allow_fault_injection=true."
        )


def detect_target_environment(ssh) -> str:
    """Detect the target operating system platform."""
    res = run_ssh_command(ssh, "uname -s", timeout=10)
    platform = (res.get("output") or "").strip().lower()
    return platform or "linux"


def check_fault_tools(ssh, scenario: str) -> List[str]:
    """Return a list of missing fault-injection binaries required for the scenario."""
    required = []
    if scenario in {"cpu", "memory", "combined"}:
        required.append("stress-ng")
    if scenario in {"disk_io", "combined"}:
        required.append("fio")

    missing = []
    for tool in required:
        res = run_ssh_command(ssh, f"command -v {shlex.quote(tool)}", timeout=10)
        if res.get("exit_code", 1) != 0:
            missing.append(tool)
    return missing


def build_fault_commands(spec: FaultSpec, run_dir: str) -> List[str]:
    """Build bounded stress-ng / fio / disk-space fault-injection commands."""
    if spec.scenario not in SCENARIO_TO_PROFILE:
        raise FaultInjectionError(
            f"Unsupported fault scenario '{spec.scenario}'. "
            f"Supported: {sorted(SCENARIO_TO_PROFILE)}"
        )

    q_dir = shlex.quote(run_dir)
    dur = int(spec.duration_seconds)
    cmds: List[str] = []

    if spec.scenario in {"cpu", "combined"}:
        if spec.scenario == "cpu":
            cmds.append(
                f"stress-ng --cpu {spec.cpu_workers} "
                f"--cpu-load {spec.cpu_load_percent} "
                f"--timeout {dur}s --metrics-brief"
            )
        else:
            cmds.append(
                f"stress-ng --cpu {spec.cpu_workers} "
                f"--cpu-load {spec.cpu_load_percent} "
                f"--vm {spec.vm_workers} --vm-bytes {spec.vm_bytes_percent}% "
                f"--vm-keep --timeout {dur}s --metrics-brief"
            )

    if spec.scenario == "memory":
        cmds.append(
            f"stress-ng --vm {spec.vm_workers} "
            f"--vm-bytes {spec.vm_bytes_percent}% "
            f"--vm-keep --timeout {dur}s --metrics-brief"
        )

    if spec.scenario in {"disk_io", "combined"}:
        # sync + fsync=1 works reliably across Linux filesystems without O_DIRECT issues.
        cmds.append(
            f"fio --name=ai_diag_io --directory={q_dir} "
            f"--rw=randrw --rwmixread=30 --bs=128k --size={spec.fio_size_mb}M "
            f"--numjobs=2 --time_based --runtime={dur} "
            f"--ioengine=sync --fsync=1 --group_reporting"
        )

    if spec.scenario == "disk_space":
        target_file = shlex.quote(f"{run_dir}/disk_fill.bin")
        size_mb = int(spec.disk_space_mb)
        cmds.append(
            f"(fallocate -l {size_mb}M {target_file} || "
            f"dd if=/dev/zero of={target_file} bs=1M count={size_mb} status=none) "
            f"&& sleep {dur}"
        )

    return cmds


def start_fault_injection(
    ssh,
    spec: FaultSpec,
    config: Optional[AppConfig] = None,
) -> Dict[str, Any]:
    """Start time-limited fault injection in the background and return run metadata."""
    cfg = config or get_config()
    max_dur = cfg.fault_injection.max_duration_seconds
    if spec.duration_seconds < 1 or spec.duration_seconds > max_dur:
        raise FaultInjectionError(
            f"duration_seconds must be between 1 and {max_dur}, "
            f"got {spec.duration_seconds}."
        )

    missing = check_fault_tools(ssh, spec.scenario)
    if missing:
        raise FaultInjectionError(
            f"Missing required fault-injection tool(s) on target: {', '.join(missing)}. "
            f"Install with: sudo apt update && sudo apt install -y {' '.join(missing)}"
        )

    run_id = uuid.uuid4().hex[:10]
    run_dir = f"{spec.work_dir.rstrip('/')}/{run_id}"
    q_dir = shlex.quote(run_dir)

    mkdir_res = run_ssh_command(ssh, f"mkdir -p {q_dir}", timeout=10)
    if mkdir_res.get("exit_code", 1) != 0:
        raise FaultInjectionError(
            f"Failed to create fault work directory {run_dir}: {mkdir_res.get('error')}"
        )

    commands = build_fault_commands(spec, run_dir)
    pids: List[int] = []

    for idx, cmd in enumerate(commands):
        log_path = shlex.quote(f"{run_dir}/fault_{idx}.log")
        # Wrap with timeout as an extra safety net so processes always exit.
        hard_timeout = spec.duration_seconds + 5
        launch_cmd = (
            f"nohup timeout {hard_timeout}s sh -c {shlex.quote(cmd)} "
            f">{log_path} 2>&1 < /dev/null & echo $!"
        )
        res = run_ssh_command(ssh, launch_cmd, timeout=10)
        if res.get("exit_code", 1) != 0:
            cleanup_faults(ssh, run_dir, pids)
            raise FaultInjectionError(
                f"Failed to launch fault command: {res.get('error')}"
            )
        pid_text = (res.get("output") or "").strip().splitlines()[-1].strip()
        if pid_text.isdigit():
            pids.append(int(pid_text))

    return {
        "run_id": run_id,
        "run_dir": run_dir,
        "pids": pids,
        "commands": commands,
    }


def cleanup_faults(ssh, run_dir: str, pids: Optional[List[int]] = None) -> None:
    """Terminate fault processes and remove temporary files safely."""
    for pid in pids or []:
        run_ssh_command(
            ssh,
            f"kill -TERM {int(pid)} 2>/dev/null || true; "
            f"sleep 0.2; kill -KILL {int(pid)} 2>/dev/null || true",
            timeout=10,
        )
    if run_dir:
        run_ssh_command(ssh, f"rm -rf {shlex.quote(run_dir)}", timeout=10)


def _measure_pressure_delta(
    scenario: str,
    baseline_metrics: Dict[str, Any],
    under_load_metrics: Dict[str, Any],
) -> Dict[str, Any]:
    """Verify that injected faults created measurable system pressure vs baseline."""
    details: List[str] = []
    detected = False

    base_cpu = baseline_metrics.get("cpu", {})
    load_cpu = under_load_metrics.get("cpu", {})
    base_mem = baseline_metrics.get("memory", {})
    load_mem = under_load_metrics.get("memory", {})

    if scenario in {"cpu", "combined"}:
        base_idle = base_cpu.get("idle_percent")
        load_idle = load_cpu.get("idle_percent")
        base_load = base_cpu.get("load_1m")
        load_load = load_cpu.get("load_1m")

        if base_idle is not None and load_idle is not None:
            busy_delta = (100.0 - load_idle) - (100.0 - base_idle)
            details.append(f"CPU busy delta: {busy_delta:+.1f}%")
            if busy_delta >= 15.0 or load_idle < 50.0:
                detected = True
        if base_load is not None and load_load is not None:
            load_delta = load_load - base_load
            details.append(f"Load 1m delta: {load_delta:+.2f}")
            if load_delta >= 0.5:
                detected = True

    if scenario in {"memory", "combined"}:
        base_avail = base_mem.get("available_percent")
        load_avail = load_mem.get("available_percent")
        if base_avail is not None and load_avail is not None:
            avail_drop = base_avail - load_avail
            details.append(f"Available memory drop: {avail_drop:+.1f}%")
            if avail_drop >= 5.0 or load_avail < 30.0:
                detected = True

    if scenario in {"disk_io", "combined"}:
        base_samples = baseline_metrics.get("samples", [])
        load_samples = under_load_metrics.get("samples", [])
        base_max_util = max(
            (s.get("utilization_percent") or 0.0 for s in base_samples), default=0.0
        )
        load_max_util = max(
            (s.get("utilization_percent") or 0.0 for s in load_samples), default=0.0
        )
        load_max_write = max(
            (s.get("write_kbps") or 0.0 for s in load_samples), default=0.0
        )
        details.append(
            f"Disk util peak: {base_max_util:.1f}% -> {load_max_util:.1f}% "
            f"(max write: {load_max_write:.1f} KB/s)"
        )
        if load_max_util > base_max_util + 5.0 or load_max_write > 100.0:
            detected = True

    if scenario == "disk_space":
        base_mounts = {
            m["mountpoint"]: m["use_percent"]
            for m in baseline_metrics.get("filesystems", [])
            if not m.get("virtual")
        }
        load_mounts = {
            m["mountpoint"]: m["use_percent"]
            for m in under_load_metrics.get("filesystems", [])
            if not m.get("virtual")
        }
        for mp, load_pct in load_mounts.items():
            base_pct = base_mounts.get(mp, load_pct)
            if load_pct > base_pct or load_pct >= 85:
                details.append(f"Filesystem {mp} usage: {base_pct}% -> {load_pct}%")
                detected = True

    return {"pressure_detected": detected, "details": details}


def verify_fault_detection(
    server_config: ServerConfig,
    spec: FaultSpec,
    config: Optional[AppConfig] = None,
    explicit_enable: bool = False,
    ssh=None,
    sleep_fn: Callable[[float], None] = time.sleep,
    run_ai: bool = True,
) -> Dict[str, Any]:
    """Run controlled fault injection and verify pressure, detection, and AI alignment."""
    cfg = config or get_config()
    authorize_fault_injection(
        server_config, config=cfg, explicit_enable=explicit_enable
    )

    profile = SCENARIO_TO_PROFILE[spec.scenario]
    question = SCENARIO_QUESTIONS[spec.scenario]
    owns_ssh = ssh is None
    run_meta: Optional[Dict[str, Any]] = None

    try:
        if owns_ssh:
            ssh = connect_ssh(server_config=server_config)

        env_type = detect_target_environment(ssh)

        # 1. Baseline measurement
        baseline_diag = collect_diagnostics(
            profile, ssh=ssh, server_config=server_config
        )
        baseline_metrics = validate_diagnostics(profile, baseline_diag)

        # 2. Inject controlled fault
        run_meta = start_fault_injection(ssh, spec, config=cfg)

        # Allow pressure to ramp up before collecting under-load metrics
        warmup = min(3, max(1, spec.duration_seconds // 3))
        sleep_fn(warmup)

        # 3. Collect diagnostics under fault load
        under_load_diag = collect_diagnostics(
            profile, ssh=ssh, server_config=server_config
        )
        under_load_metrics = validate_diagnostics(profile, under_load_diag)
        under_load_diag["validated_metrics"] = under_load_metrics

        verified_evidence = evaluate_evidence(profile, under_load_diag)
        under_load_diag["verified_evidence"] = verified_evidence

    finally:
        if run_meta is not None and cfg.fault_injection.cleanup_on_exit:
            cleanup_faults(ssh, run_meta["run_dir"], run_meta["pids"])
        if owns_ssh and ssh is not None:
            ssh.close()

    pressure_check = _measure_pressure_delta(
        spec.scenario, baseline_metrics, under_load_metrics
    )

    bottleneck_detected = verified_evidence.get("status") in {
        "bottleneck_detected",
        "warning",
    }

    ai_analysis = None
    report_warnings: List[str] = []
    ai_aligned = True

    if run_ai:
        ai_analysis = analyze_server(question, under_load_diag)
        report_warnings = validate_ai_report(ai_analysis, under_load_diag)
        ai_aligned = len(report_warnings) == 0

    passed = (
        pressure_check["pressure_detected"]
        and bottleneck_detected
        and ai_aligned
    )

    return {
        "scenario": spec.scenario,
        "profile": profile,
        "server": server_config.name,
        "host": server_config.host,
        "target_environment": env_type,
        "baseline_metrics": baseline_metrics,
        "under_load_metrics": under_load_metrics,
        "verified_evidence": verified_evidence,
        "pressure_check": pressure_check,
        "ai_analysis": ai_analysis,
        "report_warnings": report_warnings,
        "checks": {
            "pressure_detected": pressure_check["pressure_detected"],
            "bottleneck_detected": bottleneck_detected,
            "ai_evidence_aligned": ai_aligned,
        },
        "passed": passed,
    }
