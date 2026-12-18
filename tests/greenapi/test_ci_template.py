"""P08-T03: the GitHub Actions template, its rules and its commands on fixtures."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

from greenapi.ports import free_port
from tests.greenapi.fake_microcks import FakeMicrocks

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "templates" / "ci" / "greenapi-journeys.yml"
VERSIONS = ROOT / "greenapi" / "resources" / "versions.lock.json"
DEMO = ROOT / "samples" / "journey-demo"
BASELINE = ROOT / "tests" / "fixtures" / "dashboard" / "run" / "journeys-report.json"
SHA = re.compile(r"^(?P<action>[\w.-]+/[\w.-]+)(?:/[\w.-]+)?@(?P<sha>[0-9a-f]{40})$")


def quoted(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


class TemplateRulesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.text = TEMPLATE.read_text(encoding="utf-8")
        cls.workflow = yaml.safe_load(cls.text)
        cls.job = cls.workflow["jobs"]["journeys"]
        cls.steps = {step["name"]: step for step in cls.job["steps"]}

    def triggers(self) -> dict:
        return self.workflow.get("on", self.workflow.get(True))

    def test_triggers_never_use_pull_request_target(self) -> None:
        triggers = self.triggers()
        self.assertIn("pull_request", triggers)
        self.assertIn("push", triggers)
        self.assertNotIn("pull_request_target", triggers)
        code = [line for line in self.text.splitlines() if not line.lstrip().startswith("#")]
        self.assertNotIn("pull_request_target", "\n".join(code))

    def test_permissions_are_read_only_and_no_secret_is_used(self) -> None:
        self.assertEqual(self.workflow["permissions"], {"contents": "read"})
        for scope, level in self.job["permissions"].items():
            self.assertEqual(level, "read", scope)
        self.assertNotIn("secrets.", self.text)
        self.assertNotIn("git push", self.text)
        self.assertNotIn(": write", self.text)

    def test_hard_timeout_and_concurrency(self) -> None:
        self.assertEqual(self.job["timeout-minutes"], 15)
        self.assertTrue(self.workflow["concurrency"]["cancel-in-progress"])

    def test_every_action_is_pinned_by_sha_matching_versions_lock(self) -> None:
        pins = json.loads(VERSIONS.read_text(encoding="utf-8"))["actions"]
        seen = set()
        for step in self.job["steps"]:
            uses = step.get("uses")
            if not uses:
                continue
            match = SHA.match(uses)
            self.assertIsNotNone(match, f"{uses} is not pinned by a full commit SHA")
            pin = pins[match["action"]]
            self.assertEqual(match["sha"], pin["sha"], uses)
            line = next(line for line in self.text.splitlines() if uses in line)
            self.assertTrue(line.rstrip().endswith(f"# {pin['tag']}"), line)
            seen.add(match["action"])
        self.assertEqual(seen, {"actions/checkout", "actions/setup-python", "actions/setup-java",
                                "actions/cache", "actions/upload-artifact"})
        self.assertIs(self.steps["Check out"]["with"]["persist-credentials"], False)

    def test_uploads_only_the_restitution_files(self) -> None:
        upload = self.steps["Upload dashboard, report and summary"]
        self.assertEqual(upload["with"]["path"], "${{ runner.temp }}/greenapi-artefacts/")
        collect = self.steps["Collect dashboard, report and summary"]["run"]
        self.assertIn("for name in dashboard.html journeys-report.json summary.md", collect)
        for raw in ("recordings", "traces", "logs/"):
            self.assertNotIn(raw, collect)
            self.assertNotIn(raw, upload["with"]["path"])
        self.assertIn('>> "$GITHUB_STEP_SUMMARY"', collect)

    def test_runs_the_ci_profile_and_fails_on_the_verdict(self) -> None:
        command = self.steps["greenapi run --profile ci"]["run"]
        self.assertIn("greenapi --profile ci", command)
        self.assertIn("run ${BASELINE:+--baseline", command)
        self.assertIn('exit "$EXIT_CODE"', self.steps["Verdict"]["run"])

    def test_does_not_copy_the_season1_threshold_step(self) -> None:
        for key in ("green-score-threshold", "total_score", "minScore", "latest-report.json"):
            self.assertNotIn(key, self.text)


@unittest.skipIf(os.name == "nt" or shutil.which("bash") is None, "needs bash")
class TemplateCommandTests(unittest.TestCase):
    """Runs the template's own step scripts with bash on the demo fixtures."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.steps = {step["name"]: step for step in yaml.safe_load(TEMPLATE.read_text(encoding="utf-8"))["jobs"]["journeys"]["steps"]}

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.work = self.root / "repository"
        shutil.copytree(DEMO, self.work, ignore=shutil.ignore_patterns("__pycache__", "fallback", "baseline"))
        self.runner_temp = self.root / "runner-temp"
        self.runner_temp.mkdir()
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        shim = bin_dir / "greenapi"
        shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" -m greenapi "$@"\n')
        shim.chmod(0o755)
        self.output = self.root / "github-output"
        self.summary = self.root / "step-summary.md"
        self.env = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
            "HOME": str(self.root),
            "PYTHONPATH": str(ROOT),
            "PYTHONUTF8": "1",
            "RUNNER_TEMP": str(self.runner_temp),
            "GITHUB_OUTPUT": str(self.output),
            "GITHUB_STEP_SUMMARY": str(self.summary),
            "GREENAPI_CACHE_DIR": str(self.root / "cache"),
        }

    def bash(self, step: str, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", "-e", "-c", self.steps[step]["run"]],
            cwd=self.work, env={**self.env, **env}, capture_output=True, text=True, timeout=240,
        )

    def outputs(self) -> dict[str, str]:
        if not self.output.exists():
            return {}
        return dict(line.split("=", 1) for line in self.output.read_text().splitlines() if "=" in line)

    def test_install_step_refuses_the_placeholder(self) -> None:
        result = self.bash("Install greenapi", GREENAPI_SPEC="REPLACE_WITH_A_PINNED_GREENAPI")
        self.assertEqual(result.returncode, 5)
        self.assertIn("Set GREENAPI_SPEC", result.stdout)

    def test_committed_baseline_is_used_without_the_api(self) -> None:
        committed = self.work / "greenapi" / "baseline" / "journeys-report.json"
        committed.parent.mkdir(parents=True)
        shutil.copyfile(BASELINE, committed)
        result = self.bash("Baseline", GREENAPI_BASELINE="greenapi/baseline/journeys-report.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.outputs()["file"], "greenapi/baseline/journeys-report.json")

    def test_template_commands_on_the_demo_fixtures(self) -> None:
        microcks = FakeMicrocks().start()
        self.addCleanup(microcks.stop)
        port = free_port()
        python = f'"{sys.executable}"'
        overrides = {
            "GREENAPI_TARGET__URL": f"http://127.0.0.1:{port}",
            "GREENAPI_TARGET__START__COMMAND": quoted(f"{python} twin/quote_twin.py --port {port}"),
            "GREENAPI_TARGET__START__TIMEOUT_S": "30",
            "GREENAPI_TARGET__JAVA_AGENT": "false",
            "GREENAPI_RECORD__COMMAND": quoted(f"{python} play_journey.py"),
            "GREENAPI_ENDPOINTS__SPEC_ONLY": "true",
            "GREENAPI_SERVICES__COLLECTOR__MODE": "'off'",
            "GREENAPI_SERVICES__MICROCKS__MODE": "url",
            "GREENAPI_SERVICES__MICROCKS__URL": microcks.base_url,
            "GREENAPI_SERVICES__MICROCKS__ALLOW_IMPORT_ON_NAMED": "true",
            "GREENAPI_SERVICES__MICROCKS__FLUSH_DELAY_S": "0",
            # the repository's own decision for a journey with a POST step (see the template header)
            "GREENAPI_SAFETY__ALLOW_WRITES": "true",
        }
        run = self.bash("greenapi run --profile ci", BASELINE=str(BASELINE), **overrides)
        self.assertEqual(run.returncode, 0, run.stderr)
        exit_code = self.outputs()["exit_code"]
        self.assertEqual(exit_code, "3", run.stderr)

        collect = self.bash("Collect dashboard, report and summary")
        self.assertEqual(collect.returncode, 0, collect.stderr)
        artefacts = self.runner_temp / "greenapi-artefacts"
        self.assertEqual(sorted(path.name for path in artefacts.iterdir()),
                         ["dashboard.html", "journeys-report.json", "summary.md"])
        report = json.loads((artefacts / "journeys-report.json").read_text())
        self.assertEqual(report["verdict"]["exit_code"], 3)
        self.assertEqual(report["run"]["profile"], "ci")
        self.assertIn("baseline", json.dumps(report["journeys"][0]["budget"]))
        self.assertEqual(self.summary.read_text(encoding="utf-8"), (artefacts / "summary.md").read_text(encoding="utf-8"))

        verdict = self.bash("Verdict", EXIT_CODE=exit_code)
        self.assertEqual(verdict.returncode, 3)
        self.assertIn("::error title=greenapi verdict::", verdict.stdout)
        passed = self.bash("Verdict", EXIT_CODE="0")
        self.assertEqual(passed.returncode, 0)


if __name__ == "__main__":
    unittest.main()
