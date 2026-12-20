import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import linux_agent
from config import MonitoringConfig
from diagnostic_profiles import detect_issue, get_profile_commands
from evidence_engine import evaluate_evidence
from metric_validator import validate_diagnostics
from report_validator import validate_ai_report


class TestDiagnosticsPipeline(unittest.TestCase):
    def test_monitoring_intervals_applied_to_profiles(self):
        mon = MonitoringConfig(vmstat_interval=2, vmstat_count=5, iostat_interval=3, iostat_count=4)
        cmds = get_profile_commands("combined", mon)
        self.assertIn("vmstat 2 5", cmds)
        self.assertIn("iostat -x 3 4", cmds)
        self.assertEqual(detect_issue("High CPU and memory usage"), "combined")

    def test_combined_profile_validation_and_report_contradiction_check(self):
        diagnostics = {
            "issue": "combined",
            "diagnostics": {
                "nproc": {"output": "2\n", "error": "", "exit_code": 0},
                "uptime": {
                    "output": "12:00:00 up 2 days, 1 user, load average: 5.00, 3.00, 1.50\n",
                    "error": "",
                    "exit_code": 0,
                },
                "top -bn1 | head -20": {
                    "output": "%Cpu(s): 91.0 us, 5.0 sy, 0.0 ni, 4.0 id, 0.0 wa\n",
                    "error": "",
                    "exit_code": 0,
                },
                "free -m": {
                    "output": "              total        used        free      shared  buff/cache   available\nMem:           4096        3800         100          10         196         250\nSwap:          1024         600         424\n",
                    "error": "",
                    "exit_code": 0,
                },
                "df -h": {
                    "output": "Filesystem      Size  Used Avail Use% Mounted on\n/dev/sda1        50G   48G    2G  96% /\n",
                    "error": "",
                    "exit_code": 0,
                },
                "iostat -x 1 3": {
                    "output": (
                        "Device r/s w/s rkB/s wkB/s r_await w_await aqu-sz %util\n"
                        "sda 1.0 2.0 10.0 20.0 1.0 1.0 0.1 2.0\n\n"
                        "Device r/s w/s rkB/s wkB/s r_await w_await aqu-sz %util\n"
                        "sda 50.0 120.0 1000.0 8000.0 10.0 35.0 4.5 95.0\n"
                    ),
                    "error": "",
                    "exit_code": 0,
                },
            },
        }
        validated = validate_diagnostics("combined", diagnostics)
        diagnostics["validated_metrics"] = validated
        evidence = evaluate_evidence("combined", diagnostics)
        diagnostics["verified_evidence"] = evidence

        self.assertEqual(evidence["status"], "bottleneck_detected")
        self.assertIn("CPU", evidence["root_cause"])
        self.assertIn("Critically low available memory", evidence["root_cause"])
        self.assertIn("critically full", evidence["root_cause"])
        self.assertIn("High disk I/O", evidence["root_cause"])

        contradicting_ai = (
            "SYSTEM HEALTH: Healthy\n"
            "FINDINGS:\n- Everything looks fine.\n"
            "PROBABLE ROOT CAUSE: None observed.\n"
            "RECOMMENDED NEXT STEPS:\n- None."
        )
        warnings = validate_ai_report(contradicting_ai, diagnostics)
        self.assertTrue(any("contradicts verified bottleneck" in w for w in warnings))

    def test_cli_list_servers(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "servers": [
                            {"index": 1, "name": "app-server", "host": "10.0.0.1"},
                            {"index": 2, "name": "db-server", "host": "10.0.0.2"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            exit_code = linux_agent.main(["--list-servers", "--config", str(cfg_path)])
            self.assertEqual(exit_code, 0)


if __name__ == "__main__":
    unittest.main()
