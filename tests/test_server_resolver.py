import unittest

from config import AppConfig, ServerConfig
from diagnostic_profiles import detect_issue, is_troubleshooting_question
from server_resolver import ServerResolutionError, resolve_server


def _sample_config():
    return AppConfig(
        default_server="app-server",
        servers=[
            ServerConfig(
                index=1,
                name="app-server",
                host="10.0.0.11",
                aliases=["app", "app server", "server 1"],
                environment="test",
                allow_fault_injection=True,
            ),
            ServerConfig(
                index=2,
                name="db-server",
                host="10.0.0.12",
                aliases=["db", "db server", "database", "server 2"],
                environment="staging",
            ),
            ServerConfig(
                index=3,
                name="web-server",
                host="10.0.0.13",
                aliases=["web", "web server", "server 3"],
                environment="production",
            ),
        ],
    )


class TestServerResolver(unittest.TestCase):
    def setUp(self):
        self.cfg = _sample_config()

    def test_natural_language_queries(self):
        srv = resolve_server("Check server 2.", self.cfg)
        self.assertEqual(srv.name, "db-server")

        srv = resolve_server("Why is the app server CPU usage high?", self.cfg)
        self.assertEqual(srv.name, "app-server")
        self.assertEqual(detect_issue("Why is the app server CPU usage high?"), "cpu")

        srv = resolve_server("Why is the DB server slow?", self.cfg)
        self.assertEqual(srv.name, "db-server")
        self.assertEqual(detect_issue("Why is the DB server slow?"), "general")

        q_web = "Analyze disk performance on the web server."
        self.assertTrue(is_troubleshooting_question(q_web))
        srv = resolve_server(q_web, self.cfg)
        self.assertEqual(srv.name, "web-server")
        self.assertEqual(detect_issue(q_web), "disk")

    def test_explicit_target_and_default_fallback(self):
        srv = resolve_server("Why is CPU high?", self.cfg, explicit_target="web-server")
        self.assertEqual(srv.name, "web-server")

        srv = resolve_server("Why is CPU high?", self.cfg)
        self.assertEqual(srv.name, "app-server")

    def test_unknown_server_raises_clear_error(self):
        with self.assertRaises(ServerResolutionError):
            resolve_server("Check server 99.", self.cfg)

        with self.assertRaises(ServerResolutionError):
            resolve_server("Check server", self.cfg, explicit_target="nonexistent")


if __name__ == "__main__":
    unittest.main()
