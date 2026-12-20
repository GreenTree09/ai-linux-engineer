import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from config import ConfigError, load_config


class TestConfig(unittest.TestCase):
    def test_defaults_have_fault_injection_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(env_path=str(Path(tmp) / ".env"))
            self.assertFalse(cfg.fault_injection.enabled)
            self.assertEqual(cfg.ai.model, "qwen3:1.7b")
            self.assertEqual(cfg.ai.endpoint, "http://127.0.0.1:11434")
            self.assertEqual(cfg.ssh.port, 22)
            self.assertGreaterEqual(len(cfg.servers), 1)

    def test_json_config_and_env_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "ai": {"model": "qwen3:8b", "endpoint": "http://10.0.0.5:11434"},
                        "monitoring": {"vmstat_interval": 2, "vmstat_count": 4},
                        "servers": [
                            {"index": 1, "name": "app-server", "host": "10.0.1.10"},
                            {"index": 2, "name": "db-server", "host": "10.0.1.20"},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"AI_MODEL": "llama3.1:8b"}, clear=False):
                cfg = load_config(
                    config_path=str(cfg_path),
                    env_path=str(Path(tmp) / ".env"),
                    overrides={"endpoint": "http://127.0.0.1:11435"},
                )
            # CLI override > env > config.json
            self.assertEqual(cfg.ai.model, "llama3.1:8b")
            self.assertEqual(cfg.ai.endpoint, "http://127.0.0.1:11435")
            self.assertEqual(cfg.monitoring.vmstat_interval, 2)
            self.assertEqual(cfg.monitoring.vmstat_count, 4)
            self.assertEqual(len(cfg.servers), 2)
            self.assertEqual(cfg.servers[1].name, "db-server")

    def test_invalid_duration_raises_config_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "fault_injection": {
                            "default_duration_seconds": 300,
                            "max_duration_seconds": 60,
                        }
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ConfigError):
                load_config(config_path=str(cfg_path), env_path=str(Path(tmp) / ".env"))


if __name__ == "__main__":
    unittest.main()
