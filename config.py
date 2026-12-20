import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from dotenv import dotenv_values as _dotenv_values
except ImportError:  # pragma: no cover - fallback when python-dotenv is absent
    _dotenv_values = None


class ConfigError(ValueError):
    """Raised when configuration values are invalid or cannot be loaded."""


def _read_env_file(env_path: Path) -> Dict[str, str]:
    """Parse key=value pairs from an env file without mutating os.environ."""
    if not env_path.is_file():
        return {}
    if _dotenv_values is not None:
        return {
            k: v
            for k, v in _dotenv_values(dotenv_path=env_path).items()
            if v is not None
        }

    parsed: Dict[str, str] = {}
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            parsed[key] = value
    return parsed


def _parse_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"Invalid boolean value: {value!r}")


def _parse_int(value: Any, default: int, name: str, minimum: int = 1) -> int:
    if value is None or value == "":
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"Invalid integer for {name}: {value!r}") from exc
    if parsed < minimum:
        raise ConfigError(f"{name} must be >= {minimum}, got {parsed}")
    return parsed


def _parse_float(
    value: Any, default: float, name: str, minimum: float = 0.0
) -> float:
    if value is None or value == "":
        return default
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"Invalid float for {name}: {value!r}") from exc
    if parsed < minimum:
        raise ConfigError(f"{name} must be >= {minimum}, got {parsed}")
    return parsed


def _expand_path(path_value: Any, default: Path) -> Path:
    if not path_value:
        return default
    return Path(str(path_value)).expanduser()


@dataclass
class AIConfig:
    model: str = "qwen3:1.7b"
    endpoint: str = "http://127.0.0.1:11434"
    analyzer_temperature: float = 0.1
    planner_temperature: float = 0.0
    timeout_seconds: int = 60


@dataclass
class SSHConfig:
    host: str = "127.0.0.1"
    port: int = 22
    username: str = "green"
    key_path: Path = field(
        default_factory=lambda: Path.home() / ".ssh" / "ai_linux_engineer"
    )
    known_hosts: Path = field(
        default_factory=lambda: Path.home() / ".ssh" / "known_hosts"
    )
    connect_timeout: int = 10
    command_timeout: int = 30
    max_output_bytes: int = 65536


@dataclass
class MonitoringConfig:
    vmstat_interval: int = 1
    vmstat_count: int = 3
    iostat_interval: int = 1
    iostat_count: int = 3
    pidstat_interval: int = 1
    pidstat_count: int = 3
    poll_interval_seconds: int = 2


@dataclass
class FaultInjectionConfig:
    enabled: bool = False
    authorized_environments: List[str] = field(
        default_factory=lambda: ["test", "lab", "staging"]
    )
    max_duration_seconds: int = 120
    default_duration_seconds: int = 15
    work_dir: str = "/tmp/ai_linux_engineer_faults"
    cleanup_on_exit: bool = True


@dataclass
class ServerConfig:
    name: str
    host: str
    port: int = 22
    username: Optional[str] = None
    key_path: Optional[Path] = None
    known_hosts: Optional[Path] = None
    aliases: List[str] = field(default_factory=list)
    index: Optional[int] = None
    environment: str = "production"
    allow_fault_injection: bool = False
    description: str = ""

    def resolved_username(self, default_ssh: SSHConfig) -> str:
        return self.username or default_ssh.username

    def resolved_key_path(self, default_ssh: SSHConfig) -> Path:
        return self.key_path or default_ssh.key_path

    def resolved_known_hosts(self, default_ssh: SSHConfig) -> Path:
        return self.known_hosts or default_ssh.known_hosts


@dataclass
class AppConfig:
    ai: AIConfig = field(default_factory=AIConfig)
    ssh: SSHConfig = field(default_factory=SSHConfig)
    monitoring: MonitoringConfig = field(default_factory=MonitoringConfig)
    fault_injection: FaultInjectionConfig = field(
        default_factory=FaultInjectionConfig
    )
    servers: List[ServerConfig] = field(default_factory=list)
    default_server: Optional[str] = None


def _parse_server_entry(
    raw: Dict[str, Any], default_index: int, ssh_defaults: SSHConfig
) -> ServerConfig:
    name = str(raw.get("name", "")).strip()
    host = str(raw.get("host", "")).strip()
    if not name:
        raise ConfigError(f"Server entry #{default_index} is missing 'name'.")
    if not host:
        raise ConfigError(f"Server '{name}' is missing 'host'.")

    aliases = raw.get("aliases") or []
    if isinstance(aliases, str):
        aliases = [a.strip() for a in aliases.split(",") if a.strip()]

    key_val = raw.get("key_path")
    known_val = raw.get("known_hosts")

    return ServerConfig(
        name=name,
        host=host,
        port=_parse_int(raw.get("port"), ssh_defaults.port, f"server.{name}.port"),
        username=raw.get("username") or None,
        key_path=_expand_path(key_val, ssh_defaults.key_path) if key_val else None,
        known_hosts=(
            _expand_path(known_val, ssh_defaults.known_hosts) if known_val else None
        ),
        aliases=[str(a).strip() for a in aliases if str(a).strip()],
        index=_parse_int(
            raw.get("index"), default_index, f"server.{name}.index", minimum=1
        ),
        environment=str(raw.get("environment", "production")).strip().lower(),
        allow_fault_injection=_parse_bool(
            raw.get("allow_fault_injection"), default=False
        ),
        description=str(raw.get("description", "")).strip(),
    )


def load_config(
    config_path: Optional[str] = None,
    env_path: Optional[str] = None,
    overrides: Optional[Dict[str, Any]] = None,
) -> AppConfig:
    """Load centralized configuration from JSON file, .env, env vars, and overrides."""
    base_dir = Path(__file__).resolve().parent
    resolved_env = Path(env_path) if env_path else base_dir / ".env"
    dotenv_vars = _read_env_file(resolved_env)
    default_env_vars = _read_env_file(base_dir / ".env.defaults") if env_path is None else {}

    def env_get(key: str) -> Optional[str]:
        if key in os.environ:
            return os.environ[key]
        if key in dotenv_vars:
            return dotenv_vars[key]
        return None

    def env_default(key: str) -> Optional[str]:
        return default_env_vars.get(key)

    env_config_file = env_get("CONFIG_FILE") or env_get("SERVERS_CONFIG")
    candidate_path = (
        Path(config_path)
        if config_path
        else (Path(env_config_file) if env_config_file else base_dir / "config.json")
    )

    file_data: Dict[str, Any] = {}
    if candidate_path.is_file():
        try:
            file_data = json.loads(candidate_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ConfigError(
                f"Invalid JSON in config file {candidate_path}: {exc}"
            ) from exc
        if not isinstance(file_data, dict):
            raise ConfigError(f"Config file {candidate_path} must contain a JSON object.")
    elif config_path is not None:
        raise ConfigError(f"Config file not found: {candidate_path}")

    overrides = overrides or {}
    ai_raw = file_data.get("ai", {})
    ssh_raw = file_data.get("ssh", {})
    mon_raw = file_data.get("monitoring", {})
    fi_raw = file_data.get("fault_injection", {})

    def pick(override_key: Optional[str], env_keys: List[str], json_val: Any, default: Any) -> Any:
        if override_key and overrides.get(override_key) is not None:
            return overrides[override_key]
        for ek in env_keys:
            val = env_get(ek)
            if val is not None and val != "":
                return val
        if json_val is not None and json_val != "":
            return json_val
        for ek in env_keys:
            val = env_default(ek)
            if val is not None and val != "":
                return val
        return default

    ai_cfg = AIConfig(
        model=str(
            pick("model", ["AI_MODEL", "OLLAMA_MODEL"], ai_raw.get("model"), "qwen3:1.7b")
        ).strip(),
        endpoint=str(
            pick("endpoint", ["OLLAMA_HOST", "AI_ENDPOINT"], ai_raw.get("endpoint"), "http://127.0.0.1:11434")
        ).strip(),
        analyzer_temperature=_parse_float(
            pick(None, ["AI_TEMPERATURE"], ai_raw.get("analyzer_temperature"), None),
            0.1,
            "ai.analyzer_temperature",
        ),
        planner_temperature=_parse_float(
            pick(None, ["AI_PLANNER_TEMPERATURE"], ai_raw.get("planner_temperature"), None),
            0.0,
            "ai.planner_temperature",
        ),
        timeout_seconds=_parse_int(
            pick(None, ["AI_TIMEOUT_SECONDS"], ai_raw.get("timeout_seconds"), None),
            60,
            "ai.timeout_seconds",
        ),
    )

    ssh_cfg = SSHConfig(
        host=str(
            pick("host", ["SSH_HOST"], ssh_raw.get("host"), "127.0.0.1")
        ).strip(),
        port=_parse_int(
            pick("port", ["SSH_PORT"], ssh_raw.get("port"), None),
            22,
            "ssh.port",
        ),
        username=str(
            pick("username", ["SSH_USERNAME"], ssh_raw.get("username"), "green")
        ).strip(),
        key_path=_expand_path(
            pick("key_path", ["SSH_KEY_PATH"], ssh_raw.get("key_path"), None),
            Path.home() / ".ssh" / "ai_linux_engineer",
        ),
        known_hosts=_expand_path(
            pick("known_hosts", ["SSH_KNOWN_HOSTS"], ssh_raw.get("known_hosts"), None),
            Path.home() / ".ssh" / "known_hosts",
        ),
        connect_timeout=_parse_int(
            pick(None, ["SSH_CONNECT_TIMEOUT"], ssh_raw.get("connect_timeout"), None),
            10,
            "ssh.connect_timeout",
        ),
        command_timeout=_parse_int(
            pick(None, ["SSH_COMMAND_TIMEOUT"], ssh_raw.get("command_timeout"), None),
            30,
            "ssh.command_timeout",
        ),
        max_output_bytes=_parse_int(
            pick(None, ["SSH_MAX_OUTPUT_BYTES"], ssh_raw.get("max_output_bytes"), None),
            65536,
            "ssh.max_output_bytes",
            minimum=1024,
        ),
    )

    mon_cfg = MonitoringConfig(
        vmstat_interval=_parse_int(
            pick(None, ["MONITOR_VMSTAT_INTERVAL"], mon_raw.get("vmstat_interval"), None),
            1,
            "monitoring.vmstat_interval",
        ),
        vmstat_count=_parse_int(
            pick(None, ["MONITOR_VMSTAT_COUNT"], mon_raw.get("vmstat_count"), None),
            3,
            "monitoring.vmstat_count",
            minimum=2,
        ),
        iostat_interval=_parse_int(
            pick(None, ["MONITOR_IOSTAT_INTERVAL"], mon_raw.get("iostat_interval"), None),
            1,
            "monitoring.iostat_interval",
        ),
        iostat_count=_parse_int(
            pick(None, ["MONITOR_IOSTAT_COUNT"], mon_raw.get("iostat_count"), None),
            3,
            "monitoring.iostat_count",
            minimum=2,
        ),
        pidstat_interval=_parse_int(
            pick(None, ["MONITOR_PIDSTAT_INTERVAL"], mon_raw.get("pidstat_interval"), None),
            1,
            "monitoring.pidstat_interval",
        ),
        pidstat_count=_parse_int(
            pick(None, ["MONITOR_PIDSTAT_COUNT"], mon_raw.get("pidstat_count"), None),
            3,
            "monitoring.pidstat_count",
            minimum=1,
        ),
        poll_interval_seconds=_parse_int(
            pick(None, ["MONITOR_POLL_INTERVAL"], mon_raw.get("poll_interval_seconds"), None),
            2,
            "monitoring.poll_interval_seconds",
        ),
    )

    auth_envs_raw = pick(
        None,
        ["FAULT_INJECTION_AUTHORIZED_ENVS"],
        fi_raw.get("authorized_environments"),
        None,
    )
    if isinstance(auth_envs_raw, str):
        auth_envs = [e.strip().lower() for e in auth_envs_raw.split(",") if e.strip()]
    elif isinstance(auth_envs_raw, list):
        auth_envs = [str(e).strip().lower() for e in auth_envs_raw if str(e).strip()]
    else:
        auth_envs = ["test", "lab", "staging"]

    fi_enabled = _parse_bool(
        pick("fault_injection_enabled", ["FAULT_INJECTION_ENABLED"], fi_raw.get("enabled"), False),
        default=False,
    )

    fi_cfg = FaultInjectionConfig(
        enabled=fi_enabled,
        authorized_environments=auth_envs,
        max_duration_seconds=_parse_int(
            pick(None, ["FAULT_INJECTION_MAX_DURATION"], fi_raw.get("max_duration_seconds"), None),
            120,
            "fault_injection.max_duration_seconds",
        ),
        default_duration_seconds=_parse_int(
            pick(None, ["FAULT_INJECTION_DEFAULT_DURATION"], fi_raw.get("default_duration_seconds"), None),
            15,
            "fault_injection.default_duration_seconds",
        ),
        work_dir=str(
            pick(None, ["FAULT_INJECTION_WORK_DIR"], fi_raw.get("work_dir"), "/tmp/ai_linux_engineer_faults")
        ).strip(),
        cleanup_on_exit=_parse_bool(fi_raw.get("cleanup_on_exit"), default=True),
    )

    if fi_cfg.default_duration_seconds > fi_cfg.max_duration_seconds:
        raise ConfigError(
            "fault_injection.default_duration_seconds cannot exceed "
            "fault_injection.max_duration_seconds."
        )

    servers_raw = file_data.get("servers", [])
    if not isinstance(servers_raw, list):
        raise ConfigError("'servers' in config file must be a list.")

    servers = [
        _parse_server_entry(entry, idx, ssh_cfg)
        for idx, entry in enumerate(servers_raw, start=1)
    ]

    if not servers:
        servers = [
            ServerConfig(
                name="default-server",
                host=ssh_cfg.host,
                port=ssh_cfg.port,
                username=ssh_cfg.username,
                key_path=ssh_cfg.key_path,
                known_hosts=ssh_cfg.known_hosts,
                aliases=["default", "localhost", "server 1"],
                index=1,
                environment="test" if ssh_cfg.host in {"127.0.0.1", "localhost"} else "production",
                allow_fault_injection=False,
                description="Default target server",
            )
        ]

    default_server = (
        overrides.get("default_server")
        or os.environ.get("DEFAULT_SERVER")
        or file_data.get("default_server")
        or servers[0].name
    )

    return AppConfig(
        ai=ai_cfg,
        ssh=ssh_cfg,
        monitoring=mon_cfg,
        fault_injection=fi_cfg,
        servers=servers,
        default_server=default_server,
    )


_CACHED_CONFIG: Optional[AppConfig] = None


def get_config() -> AppConfig:
    """Return the cached global AppConfig, loading it on first access."""
    global _CACHED_CONFIG
    if _CACHED_CONFIG is None:
        _CACHED_CONFIG = load_config()
    return _CACHED_CONFIG


def reset_config(new_config: Optional[AppConfig] = None) -> AppConfig:
    """Reset or replace the cached global AppConfig (useful in CLI and tests)."""
    global _CACHED_CONFIG
    _CACHED_CONFIG = new_config if new_config is not None else load_config()
    return _CACHED_CONFIG
