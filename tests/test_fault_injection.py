import unittest
from unittest import mock

from config import AppConfig, FaultInjectionConfig, ServerConfig
from fault_injector import (
    FaultInjectionError,
    FaultSpec,
    authorize_fault_injection,
    build_fault_commands,
    verify_fault_detection,
)


def _test_config(enabled=True):
    return AppConfig(
        fault_injection=FaultInjectionConfig(
            enabled=enabled,
            authorized_environments=["test", "lab", "staging"],
            max_duration_seconds=60,
            default_duration_seconds=10,
        ),
        servers=[
            ServerConfig(
                index=1,
                name="app-test",
                host="127.0.0.1",
                environment="test",
                allow_fault_injection=True,
            ),
            ServerConfig(
                index=2,
                name="prod-web",
                host="10.0.0.20",
                environment="production",
                allow_fault_injection=False,
            ),
        ],
    )


class TestFaultInjection(unittest.TestCase):
    def test_disabled_by_default_and_production_blocked(self):
        cfg_disabled = _test_config(enabled=False)
        with self.assertRaises(FaultInjectionError):
            authorize_fault_injection(cfg_disabled.servers[0], cfg_disabled)

        cfg_enabled = _test_config(enabled=True)
        # Production server must always be rejected
        with self.assertRaises(FaultInjectionError):
            authorize_fault_injection(
                cfg_enabled.servers[1], cfg_enabled, explicit_enable=True
            )

        # Authorized test server succeeds when enabled
        authorize_fault_injection(cfg_enabled.servers[0], cfg_enabled)

    def test_build_fault_commands_all_scenarios(self):
        run_dir = "/tmp/ai_linux_engineer_faults/abc123"
        cpu_cmds = build_fault_commands(FaultSpec(scenario="cpu", duration_seconds=10), run_dir)
        self.assertTrue(any("stress-ng --cpu" in c for c in cpu_cmds))

        mem_cmds = build_fault_commands(FaultSpec(scenario="memory", duration_seconds=10), run_dir)
        self.assertTrue(any("stress-ng --vm" in c for c in mem_cmds))

        io_cmds = build_fault_commands(FaultSpec(scenario="disk_io", duration_seconds=10), run_dir)
        self.assertTrue(any("fio" in c and "--ioengine=sync" in c for c in io_cmds))

        space_cmds = build_fault_commands(
            FaultSpec(scenario="disk_space", duration_seconds=10, disk_space_mb=64), run_dir
        )
        self.assertTrue(any("fallocate" in c for c in space_cmds))

        comb_cmds = build_fault_commands(FaultSpec(scenario="combined", duration_seconds=10), run_dir)
        self.assertEqual(len(comb_cmds), 2)

    def test_verify_fault_detection_cpu_end_to_end_and_cleanup(self):
        cfg = _test_config(enabled=True)
        srv = cfg.servers[0]
        spec = FaultSpec(scenario="cpu", duration_seconds=10)

        baseline_diag = {
            "server": srv.host,
            "server_name": srv.name,
            "issue": "cpu",
            "diagnostics": {
                "nproc": {"output": "4\n", "error": "", "exit_code": 0},
                "uptime": {
                    "output": " 12:00:00 up 1 day,  1 user,  load average: 0.20, 0.15, 0.10\n",
                    "error": "",
                    "exit_code": 0,
                },
                "top -bn1 | head -20": {
                    "output": "%Cpu(s):  2.0 us,  1.0 sy,  0.0 ni, 97.0 id,  0.0 wa\n",
                    "error": "",
                    "exit_code": 0,
                },
                "vmstat 1 3": {
                    "output": "procs -----------memory---------- ---swap-- -----io---- -system-- ------cpu-----\n r  b   swpd   free   buff  cache   si   so    bi    bo   in   cs us sy id wa st\n 0  0      0 4000000 100000 500000  0    0     0     0   10   20  2  1 97  0  0\n 0  0      0 4000000 100000 500000  0    0     0     0   10   20  2  1 97  0  0\n",
                    "error": "",
                    "exit_code": 0,
                },
            },
        }
        under_load_diag = {
            "server": srv.host,
            "server_name": srv.name,
            "issue": "cpu",
            "diagnostics": {
                "nproc": {"output": "4\n", "error": "", "exit_code": 0},
                "uptime": {
                    "output": " 12:00:05 up 1 day,  1 user,  load average: 7.50, 2.10, 0.80\n",
                    "error": "",
                    "exit_code": 0,
                },
                "top -bn1 | head -20": {
                    "output": "%Cpu(s): 94.0 us,  4.0 sy,  0.0 ni,  2.0 id,  0.0 wa\n",
                    "error": "",
                    "exit_code": 0,
                },
                "vmstat 1 3": {
                    "output": "procs -----------memory---------- ---swap-- -----io---- -system-- ------cpu-----\n r  b   swpd   free   buff  cache   si   so    bi    bo   in   cs us sy id wa st\n 0  0      0 4000000 100000 500000  0    0     0     0   10   20  2  1 97  0  0\n 8  0      0 3900000 100000 500000  0    0     0     0  500 900 94  4  2  0  0\n",
                    "error": "",
                    "exit_code": 0,
                },
            },
        }

        aligned_ai = (
            "SYSTEM HEALTH: Critical - CPU saturation detected.\n"
            "FINDINGS:\n"
            "- CPU usage is 98.0% busy (2.0% idle) with load average 7.50 across 4 cores.\n"
            "PROBABLE ROOT CAUSE: CPU saturation caused by high user-space compute load.\n"
            "RECOMMENDED NEXT STEPS:\n"
            "- Inspect top CPU-consuming processes with ps."
        )

        fake_ssh = mock.MagicMock()

        def fake_run_ssh(ssh, command, timeout=None, max_output=None, force_c_locale=True):
            if command == "uname -s":
                return {"output": "Linux\n", "error": "", "exit_code": 0}
            if command.startswith("command -v"):
                return {"output": "/usr/bin/stress-ng\n", "error": "", "exit_code": 0}
            if command.startswith("nohup "):
                return {"output": "43210\n", "error": "", "exit_code": 0}
            return {"output": "", "error": "", "exit_code": 0}

        with mock.patch("fault_injector.run_ssh_command", side_effect=fake_run_ssh), \
             mock.patch("fault_injector.collect_diagnostics", side_effect=[baseline_diag, under_load_diag]), \
             mock.patch("fault_injector.analyze_server", return_value=aligned_ai), \
             mock.patch("fault_injector.cleanup_faults") as mock_cleanup:
            result = verify_fault_detection(
                server_config=srv,
                spec=spec,
                config=cfg,
                ssh=fake_ssh,
                sleep_fn=lambda _: None,
                run_ai=True,
            )

        self.assertEqual(result["target_environment"], "linux")
        self.assertTrue(result["checks"]["pressure_detected"])
        self.assertTrue(result["checks"]["bottleneck_detected"])
        self.assertTrue(result["checks"]["ai_evidence_aligned"])
        self.assertTrue(result["passed"])
        mock_cleanup.assert_called_once()


if __name__ == "__main__":
    unittest.main()
