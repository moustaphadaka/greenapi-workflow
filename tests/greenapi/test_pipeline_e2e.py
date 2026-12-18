"""Offline end-to-end run of the demo journey (P10-T01, P11, P12-T01).

The Python twin of the orchestrator is the target, started by greenapi with
its dependency base URLs pointing to the recorder's egress routes; the
dependencies are mocked by an in-process fake of Microcks fed with the demo
contracts. No container, no network beyond loopback.
"""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from greenapi.config import load_config
from greenapi.orchestrator import RunOptions, execute
from greenapi.ports import free_port
from greenapi.runtime import Hooks
from tests.greenapi.fake_microcks import FakeMicrocks

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "samples" / "journey-demo"


def quoted(text: str) -> str:
    """A --set value kept as a string by the YAML parser."""

    return "'" + text.replace("'", "''") + "'"


def demo_config(reports: Path, port: int, *extra: str):
    python = f'"{sys.executable}"'
    return load_config(
        DEMO / "greenapi.yaml",
        profile="demo",
        set_values=[
            f"target.url=http://127.0.0.1:{port}",
            "target.start.command=" + quoted(f"{python} twin/quote_twin.py --port {port}"),
            "target.java_agent=false",
            "target.start.timeout_s=30",
            "services.collector.mode=off",
            "services.microcks.flush_delay_s=0",
            "record.command=" + quoted(f"{python} play_journey.py"),
            "endpoints.spec_only=true",
            f"report.dir={reports}",
            "report.open=false",
            *extra,
        ],
        environment={},
    )


class DemoPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.microcks = FakeMicrocks().start()
        os.environ["GREENAPI_CACHE_DIR"] = str(self.root / "cache")

    def tearDown(self) -> None:
        self.microcks.stop()
        self.temporary.cleanup()

    def run_demo(self, *extra: str, options: RunOptions | None = None):
        port = free_port()
        config = demo_config(self.root / "reports", port, *extra)
        hooks = Hooks(start_microcks=lambda runtime: self.microcks.base_url, trace_flush_s=0)
        stdout, stderr = io.StringIO(), io.StringIO()
        code = execute(
            config,
            options or RunOptions(interactive=False, preflight=False),
            hooks=hooks,
            stdout=stdout,
            stderr=stderr,
        )
        latest = json.loads((self.root / "reports" / "latest.json").read_text())
        run_dir = self.root / "reports" / latest["path"]
        return code, run_dir, stdout.getvalue(), stderr.getvalue()

    def test_full_pipeline_on_the_demo_journey(self) -> None:
        code, run_dir, out, err = self.run_demo()
        report = json.loads((run_dir / "journeys-report.json").read_text())
        manifest = json.loads((run_dir / "run.json").read_text())
        self.assertEqual(
            {name: stage["status"] for name, stage in manifest["stages"].items()},
            {name: "ok" for name in ("endpoints", "record", "mock", "model", "replay", "analyze", "simulate", "gate")},
            err,
        )
        journey = report["journeys"][0]
        self.assertEqual(journey["status"], "completed", err)
        self.assertEqual(journey["metrics"]["external_calls"], 5)
        self.assertEqual(journey["metrics"]["internal_calls"], 7)
        kinds = sorted({signal["kind"] for signal in journey["signals"]})
        for kind in ("n_plus_one", "duplicate_call", "over_fetching", "uncached_exchange", "polling", "uncompressed_exchange"):
            self.assertIn(kind, kinds, err)
        self.assertEqual(code, 3, err)
        self.assertEqual(report["verdict"]["exit_code"], 3)
        self.assertEqual(journey["budget"]["status"], "failed")
        simulation = journey["simulation"]
        self.assertEqual(simulation["label"], "simulated on mocks")
        self.assertLess(simulation["delta"]["calls"], 0)
        self.assertLess(simulation["delta"]["wire_bytes"], 0)
        self.assertEqual(report["microcks"]["cross_check"], "match")
        self.assertIn("Verdict: failed (exit 3)", out)


if __name__ == "__main__":
    unittest.main()
