from __future__ import annotations

import json
import shlex
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

from greenapi.errors import EnvironmentProblem
from greenapi.observers.target import (
    TargetWiring,
    agent_environment,
    env_lines,
    health_url,
    http_ok,
    target_environment,
)
from greenapi.ports import free_port

FAKE_TARGET = Path(__file__).with_name("fake_target.py")
CONFIG = {
    "target": {"url": "http://127.0.0.1:8081", "start": {"command": None, "env": {"SPRING_PROFILES_ACTIVE": "demo"},
                                                      "health": "/actuator/health", "timeout_s": 20}},
    "dependencies": [
        {"name": "pricing", "env": "PRICING_API_URL", "mode": "mock"},
        {"name": "customers", "env": "CUSTOMERS_API_URL", "mode": "real"},
        {"name": "documents", "env": None, "mode": "mock"},
    ],
}


def command_line(*args: str) -> str:
    parts = [sys.executable, str(FAKE_TARGET), *args]
    return subprocess.list2cmdline(parts) if sys.platform == "win32" else " ".join(shlex.quote(p) for p in parts)


class EnvironmentTests(unittest.TestCase):
    def test_dependencies_point_to_egress_routes_and_agent_is_attached(self) -> None:
        agent = agent_environment(agent_jar="/cache/agent.jar", endpoint="http://127.0.0.1:14318", service="demo",
                                  run_id="r1", existing_java_tool_options="-Xmx256m")
        env = target_environment(CONFIG, {"pricing": "http://127.0.0.1:18081", "customers": "http://127.0.0.1:18082",
                                          "documents": "http://127.0.0.1:18083"}, agent)
        self.assertEqual(env["PRICING_API_URL"], "http://127.0.0.1:18081")
        self.assertEqual(env["CUSTOMERS_API_URL"], "http://127.0.0.1:18082")
        self.assertEqual(env["SPRING_PROFILES_ACTIVE"], "demo")
        self.assertEqual(env["JAVA_TOOL_OPTIONS"], "-Xmx256m -javaagent:/cache/agent.jar")
        self.assertEqual(env["OTEL_EXPORTER_OTLP_ENDPOINT"], "http://127.0.0.1:14318")
        self.assertEqual(env["OTEL_METRICS_EXPORTER"], "none")
        self.assertEqual(env["OTEL_LOGS_EXPORTER"], "none")
        self.assertEqual(env["OTEL_RESOURCE_ATTRIBUTES"], "greenapi.run=r1")
        self.assertIn("etag", env["OTEL_INSTRUMENTATION_HTTP_CLIENT_CAPTURE_RESPONSE_HEADERS"])
        self.assertNotIn("documents", json.dumps(env))

    def test_env_lines_for_powershell_and_posix(self) -> None:
        env = {"PRICING_API_URL": "http://127.0.0.1:1", "JAVA_TOOL_OPTIONS": "-javaagent:C:\\a b\\it's.jar"}
        self.assertEqual(env_lines(env, "powershell"), [
            "$env:JAVA_TOOL_OPTIONS = '-javaagent:C:\\a b\\it''s.jar'",
            "$env:PRICING_API_URL = 'http://127.0.0.1:1'",
        ])
        self.assertEqual(env_lines(env, "posix")[0], "export JAVA_TOOL_OPTIONS='-javaagent:C:\\a b\\it'\\''s.jar'")

    def test_health_url(self) -> None:
        self.assertEqual(health_url(CONFIG), "http://127.0.0.1:8081/actuator/health")


class WiringTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.port = free_port()

    def config(self, command: str | None, timeout_s: float = 20) -> dict:
        return {**CONFIG, "target": {"url": f"http://127.0.0.1:{self.port}", "start": {
            **CONFIG["target"]["start"], "command": command, "timeout_s": timeout_s}}}

    def test_starts_the_target_with_its_wiring_and_stops_it(self) -> None:
        wiring = TargetWiring(self.config(command_line(str(self.port))), run_dir=Path(self.temp.name),
                              egress_urls={"pricing": "http://127.0.0.1:18081"}, out=lambda line: None)
        self.addCleanup(wiring.stop)
        self.assertEqual(wiring.ensure_started(), "started")
        self.assertEqual(wiring.ensure_started(), "started")
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                f"http://127.0.0.1:{self.port}/wiring", timeout=5) as response:
            seen = json.loads(response.read())
        self.assertEqual(seen["PRICING_API_URL"], "http://127.0.0.1:18081")
        process = wiring.process
        wiring.stop()
        self.assertFalse(process.running())
        self.assertFalse(http_ok(f"http://127.0.0.1:{self.port}/actuator/health"))
        self.assertIn("fake target listening", (Path(self.temp.name) / "logs" / "target.log").read_text())

    def test_early_exit_reports_the_log_tail(self) -> None:
        wiring = TargetWiring(self.config(command_line(str(self.port), "--exit-early")), run_dir=Path(self.temp.name),
                              egress_urls={}, out=lambda line: None)
        with self.assertRaises(EnvironmentProblem) as failed:
            wiring.ensure_started()
        self.assertIn("boom: missing configuration", str(failed.exception))

    def test_without_command_prints_both_syntaxes_then_waits(self) -> None:
        lines = []
        answers = iter([False, False, True])
        wiring = TargetWiring(self.config(None), run_dir=Path(self.temp.name), egress_urls={"pricing": "http://127.0.0.1:1"},
                              probe=lambda url: next(answers), sleep=lambda s: None, out=lines.append)
        self.assertEqual(wiring.ensure_started(), "waited")
        text = "\n".join(lines)
        self.assertIn("$env:PRICING_API_URL = 'http://127.0.0.1:1'", text)
        self.assertIn("export PRICING_API_URL='http://127.0.0.1:1'", text)

    def test_timeout_is_an_environment_problem(self) -> None:
        ticks = iter(range(0, 1000, 5))
        wiring = TargetWiring(self.config(None, timeout_s=10), run_dir=Path(self.temp.name), egress_urls={},
                              probe=lambda url: False, sleep=lambda s: None, clock=lambda: next(ticks), out=lambda l: None)
        with self.assertRaises(EnvironmentProblem) as late:
            wiring.ensure_started()
        self.assertIn("target.start.timeout_s", late.exception.describe())

    def test_already_running_target_is_reused_with_a_warning(self) -> None:
        lines = []
        wiring = TargetWiring(self.config("never-run"), run_dir=Path(self.temp.name), egress_urls={},
                              probe=lambda url: True, out=lines.append)
        self.assertEqual(wiring.ensure_started(), "external")
        self.assertIn("did not start it", lines[0])


if __name__ == "__main__":
    unittest.main()
