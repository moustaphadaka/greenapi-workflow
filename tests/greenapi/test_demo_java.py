"""The conf cut on the Spring Boot orchestrator itself (P11-T01, P11-T03).

Skipped unless a JDK is on the PATH and the orchestrator is built
(``mvn -q -f samples/journey-demo/orchestrator/pom.xml package``). The
dependencies are mocked by the in-process fake of Microcks; the Java agent
and the Collector are off, so the SQL N+1 (database spans) is not covered
here: the spike (P01) owns that check.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from greenapi.demo import DemoSettings, orchestrator_jar, play
from greenapi.ports import free_port
from greenapi.runtime import Hooks
from tests.greenapi.fake_microcks import FakeMicrocks

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "samples" / "journey-demo"


@unittest.skipUnless(shutil.which("java") and orchestrator_jar(DEMO).is_file(),
                     "needs a JDK and the built orchestrator (mvn -f samples/journey-demo/orchestrator/pom.xml package)")
class SpringBootDemoTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.microcks = FakeMicrocks().start()
        self.cache = os.environ.get("GREENAPI_CACHE_DIR")
        os.environ["GREENAPI_CACHE_DIR"] = str(self.root / "cache")

    def tearDown(self) -> None:
        self.microcks.stop()
        if self.cache is None:
            os.environ.pop("GREENAPI_CACHE_DIR", None)
        else:
            os.environ["GREENAPI_CACHE_DIR"] = self.cache
        self.temporary.cleanup()

    def test_conf_cut_fails_then_passes_on_the_orchestrator(self) -> None:
        reports = self.root / "reports"
        settings = DemoSettings(
            config_path=DEMO / "greenapi.yaml",
            twin=False,
            environment={},
            set_values=[
                f"target.url=http://127.0.0.1:{free_port()}",
                "target.java_agent=false",
                "target.start.timeout_s=120",
                "services.collector.mode=off",
                "services.microcks.flush_delay_s=0",
                "endpoints.spec_only=true",
                f"report.dir={reports}",
            ],
        )
        out, err = io.StringIO(), io.StringIO()
        hooks = Hooks(start_microcks=lambda runtime: self.microcks.base_url, trace_flush_s=0)
        code = play("conf", settings, interactive=False, hooks=hooks, run_root=reports, preflight=False, stdout=out, stderr=err)
        self.assertEqual(code, 0, err.getvalue()[-4000:])
        self.assertIn("orchestrateur Spring Boot", out.getvalue())
        runs = json.loads((reports / "index.json").read_text())["runs"]
        baseline, fixed = (json.loads((reports / "runs" / item["id"] / "journeys-report.json").read_text())["journeys"][0]
                           for item in runs)

        self.assertEqual(baseline["metrics"]["external_calls"], 5)
        self.assertEqual(baseline["metrics"]["internal_calls"], 7)
        kinds = {signal["kind"] for signal in baseline["signals"]}
        for kind in ("n_plus_one", "duplicate_call", "over_fetching", "polling", "uncached_exchange", "uncompressed_exchange"):
            self.assertIn(kind, kinds)
        self.assertEqual(baseline["budget"]["status"], "failed")
        self.assertGreater(baseline["metrics"]["wire_bytes"], 150_000)  # the ~200 KB documents payload

        self.assertEqual(fixed["budget"]["status"], "passed")
        fixed_kinds = {signal["kind"] for signal in fixed["signals"]}
        for kind in ("n_plus_one", "duplicate_call", "polling", "uncompressed_exchange"):
            self.assertNotIn(kind, fixed_kinds)
        self.assertLess(fixed["metrics"]["external_calls"], baseline["metrics"]["external_calls"])
        self.assertLess(fixed["metrics"]["wire_bytes"], 10_000)


if __name__ == "__main__":
    unittest.main()
