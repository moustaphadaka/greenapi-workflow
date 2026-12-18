"""The endpoints stage around the unchanged season-1 analyzer (P06-T04)."""

from __future__ import annotations

import copy
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

from greenapi.config import DEFAULTS
from greenapi.endpoints import (
    BOOTSTRAP,
    analyzer_command,
    endpoint_exit_code,
    endpoint_results,
    run_endpoints,
)
from greenapi.errors import EnvironmentProblem, InputError
from greenapi.safety import SafetyError
from tests.greenapi import goldens

ROOT = Path(__file__).resolve().parents[2]
SPEC = ROOT / "tests" / "fixtures" / "season1" / "openapi.yaml"
GOLDEN_REPORT = ROOT / "tests" / "goldens" / "season1" / "analyzer-latest-report.json"


def make_config(**sections):
    config = copy.deepcopy(DEFAULTS)
    for section, values in sections.items():
        if isinstance(values, dict):
            config[section].update(values)
        else:
            config[section] = values
    return config


FAKE_ANALYZER = r'''
import json, shutil, sys
from pathlib import Path
out = Path(sys.argv[sys.argv.index("--output-dir") + 1])
out.mkdir(parents=True, exist_ok=True)
(out / "argv.json").write_text(json.dumps({"orig_argv": sys.orig_argv, "argv": sys.argv}))
shutil.copy(GOLDEN, out / "latest-report.json")
'''


class EndpointsStageTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.run_dir = Path(self._tmp.name) / "run"
        (self.run_dir / "logs").mkdir(parents=True)

    def tearDown(self):
        self._tmp.cleanup()

    def test_spec_only_outputs_match_the_season1_goldens_and_never_install_spectral(self):
        stubs = Path(self._tmp.name) / "stubs"
        stubs.mkdir()
        marker = Path(self._tmp.name) / "npx-called"
        for name in ("npx", "npm"):
            script = stubs / name
            script.write_text(f"#!/bin/sh\ntouch {marker}\nexit 1\n", encoding="utf-8")
            script.chmod(script.stat().st_mode | stat.S_IEXEC)
        environment = {**os.environ, "PATH": f"{stubs}{os.pathsep}{os.environ.get('PATH', '')}"}
        config = make_config(target={"openapi": str(SPEC)}, endpoints={"spec_only": True, "min_score": 30}, project={"name": "golden"})
        block = run_endpoints(config, self.run_dir, which=lambda name: None, environment=environment)
        self.assertFalse(marker.exists(), "npx or npm must never be invoked")
        self.assertEqual("skipped", block["spectral"])
        self.assertEqual({"total": 36, "max": 123}, block["score"])
        self.assertEqual("endpoints/index.html", block["dashboard"])
        out = self.run_dir / "endpoints"
        replacements = {str(out): "<out>", str(ROOT): "<root>"}
        report = json.loads((out / "latest-report.json").read_text(encoding="utf-8"))
        goldens.check_json("season1/analyzer-latest-report.json", goldens.normalise(report, replacements))
        markdown = goldens.normalise_text((out / "index.md").read_text(encoding="utf-8"), replacements)
        goldens.check_text("season1/dashboard-index.md", markdown)
        self.assertFalse((ROOT / "dashboard" / "index.html").exists() and (ROOT / "dashboard" / "index.html").stat().st_mtime > out.stat().st_mtime)
        self.assertEqual(0, endpoint_exit_code(block))
        self.assertEqual(1, endpoint_exit_code({**block, "min_score": 90}))

    def test_bearer_token_never_reaches_the_command_line(self):
        fake = Path(self._tmp.name) / "fake-analyzer.py"
        fake.write_text(FAKE_ANALYZER.replace("GOLDEN", repr(str(GOLDEN_REPORT))), encoding="utf-8")
        config = make_config(target={"url": "http://127.0.0.1:8081", "auth": {"bearer_env": "DEMO_TOKEN"}})
        environment = {**os.environ, "DEMO_TOKEN": "s3cr3t-token-value"}
        block = run_endpoints(config, self.run_dir, analyzer=fake, which=lambda name: None, environment=environment)
        seen = json.loads((self.run_dir / "endpoints" / "argv.json").read_text(encoding="utf-8"))
        self.assertNotIn("s3cr3t-token-value", " ".join(seen["orig_argv"]))
        self.assertEqual(["--bearer", "s3cr3t-token-value"], seen["argv"][-2:])
        self.assertIn("--methods", seen["argv"])
        self.assertEqual("get", seen["argv"][seen["argv"].index("--methods") + 1])
        self.assertIn("--skip-dashboard", seen["argv"])
        self.assertNotIn("--enable-geoip", seen["argv"])
        self.assertEqual("live", block["mode"])
        log = (self.run_dir / "logs" / "endpoints-analyzer.log").read_text(encoding="utf-8")
        self.assertNotIn("s3cr3t-token-value", log)

    def test_command_without_token_and_with_spectral(self):
        config = make_config(target={"openapi": str(SPEC)}, endpoints={"adr_dir": "/adrs"})
        command, env = analyzer_command(config, Path("/out"), analyzer=Path("/a.py"), spectral=True, python="py")
        self.assertEqual(["py", "/a.py", "--target"], command[:3])
        self.assertNotIn("--skip-spectral", command)
        self.assertIn("--adr-dir", command)
        self.assertEqual({}, env)
        bootstrap, env = analyzer_command(make_config(target={"auth": {"bearer_env": "T"}}), Path("/out"), analyzer=Path("/a.py"), spectral=False, python="py")
        self.assertEqual(["py", "-c", BOOTSTRAP, "/a.py"], bootstrap[:4])
        self.assertIn("--skip-spectral", bootstrap)
        self.assertEqual({"GREENAPI_BEARER_ENV": "T"}, env)

    def test_refusals_and_failures(self):
        outside = make_config(target={"url": "https://api.example.com"})
        with self.assertRaises(SafetyError) as caught:
            run_endpoints(outside, self.run_dir)
        self.assertEqual(5, caught.exception.exit_code)
        missing = make_config(target={"openapi": str(Path(self._tmp.name) / "missing.yaml")})
        with self.assertRaises(InputError):
            run_endpoints(missing, self.run_dir)
        silent = Path(self._tmp.name) / "silent.py"
        silent.write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
        with self.assertRaises(EnvironmentProblem) as caught:
            run_endpoints(make_config(), self.run_dir, analyzer=silent, which=lambda name: None)
        self.assertEqual(6, caught.exception.exit_code)

    def test_green_definition_on_season1_output(self):
        report = json.loads(GOLDEN_REPORT.read_text(encoding="utf-8"))
        endpoints, green = endpoint_results(report, 30)
        by_name = {item["endpoint"]: item for item in endpoints}
        self.assertIn("GET /items/{id}", by_name)
        compression = next(rule for rule in by_name["GET /items/{id}"]["rules"] if rule["rule"] == "DE01_compression")
        self.assertFalse(compression["passed"])
        self.assertFalse(by_name["GET /items/{id}"]["green"])
        self.assertFalse(green)
        self.assertTrue(all(not rule["rule"].startswith("AR") for item in endpoints for rule in item["rules"]))
        self.assertIsNone(endpoint_results(report, None)[1])


if __name__ == "__main__":
    unittest.main()
