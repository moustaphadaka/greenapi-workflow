"""Season-1 locator, packaging and compatibility goldens (P02-T01, P02-T05)."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from greenapi import season1
from tests.greenapi import goldens

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"


def _run(args: list[str], cwd: Path = ROOT, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
        timeout=300,
    )


class LocatorTests(unittest.TestCase):
    def test_prefers_the_clone_files(self) -> None:
        self.assertEqual(season1.season1_root(), ROOT)
        self.assertTrue(season1.season1_file(season1.ANALYZER).is_file())

    def test_loads_adr_rules_by_path(self) -> None:
        module = season1.load_adr_rules()
        self.assertIn("has_pagination_params", module.CHECKERS)
        self.assertTrue(callable(module.evaluate_adrs))


@unittest.skipIf(os.environ.get("GREENAPI_SKIP_SLOW") == "1", "slow packaging test disabled")
class PackagingTests(unittest.TestCase):
    def test_wheel_carries_byte_identical_copy_and_runs_outside_the_clone(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            temp = Path(temporary)
            build = _run(
                [sys.executable, "-m", "pip", "wheel", str(ROOT), "--no-deps", "--no-build-isolation", "-q", "-w", str(temp / "dist")],
            )
            if build.returncode != 0:
                self.skipTest(f"cannot build a wheel here: {build.stderr[-400:]}")
            wheel = next((temp / "dist").glob("greenapi-*.whl"))
            with zipfile.ZipFile(wheel) as archive:
                for relative in season1.SEASON1_FILES:
                    packaged = archive.read(f"greenapi/_season1/{relative}")
                    self.assertEqual(packaged, (ROOT / relative).read_bytes(), relative)
            target = temp / "site"
            install = _run([sys.executable, "-m", "pip", "install", "--no-deps", "-q", "--target", str(target), str(wheel)])
            self.assertEqual(install.returncode, 0, install.stderr)
            config = temp / "greenapi.yaml"
            config.write_text("version: 1\n", encoding="utf-8")
            env = {**os.environ, "PYTHONPATH": str(target)}
            outside = temp / "elsewhere"
            outside.mkdir()
            probe = _run(
                [sys.executable, "-c", "import greenapi, greenapi.season1 as s; print(greenapi.__file__); print(s.season1_root())"],
                cwd=outside,
                env=env,
            )
            self.assertEqual(probe.returncode, 0, probe.stderr)
            module_file, root = probe.stdout.strip().splitlines()
            self.assertTrue(module_file.startswith(str(target)), module_file)
            self.assertEqual(Path(root), target / "greenapi" / "_season1")
            version = _run([sys.executable, "-m", "greenapi", "version"], cwd=outside, env=env)
            self.assertEqual(version.returncode, 0, version.stderr)
            validate = _run([sys.executable, "-m", "greenapi", "--config", str(config), "config", "validate"], cwd=outside, env=env)
            self.assertEqual(validate.returncode, 0, validate.stderr)


class Season1GoldenTests(unittest.TestCase):
    """Season-1 outputs must not change when shared files change (NFR-003)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._temporary = tempfile.TemporaryDirectory()
        cls.out = Path(cls._temporary.name)
        cls.analyzer = _run(
            [
                sys.executable,
                str(ROOT / season1.ANALYZER),
                "--swagger",
                str(FIXTURES / "season1" / "openapi.yaml"),
                "--swagger-only",
                "--skip-spectral",
                "--skip-dashboard",
                "--methods",
                "get",
                "--output-dir",
                str(cls.out),
                "--appname",
                "golden",
            ]
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls._temporary.cleanup()

    def _replacements(self) -> dict[str, str]:
        return {str(self.out): "<out>", str(ROOT): "<root>"}

    def test_analyzer_report_matches_golden(self) -> None:
        self.assertEqual(self.analyzer.returncode, 0, self.analyzer.stderr[-2000:])
        report = json.loads((self.out / "latest-report.json").read_text(encoding="utf-8"))
        mapping = json.loads((self.out / "analysis" / "rule-resource-mapping.json").read_text(encoding="utf-8"))
        goldens.check_json("season1/analyzer-latest-report.json", goldens.normalise(report, self._replacements()))
        goldens.check_json("season1/rule-resource-mapping.json", goldens.normalise(mapping, self._replacements()))
        summary = goldens.normalise_text(self.analyzer.stdout, self._replacements())
        summary = "\n".join(line for line in summary.splitlines() if "green-score-report-" not in line)
        goldens.check_text("season1/analyzer-stdout.txt", summary + "\n")

    def test_season1_dashboard_matches_golden(self) -> None:
        self.assertEqual(self.analyzer.returncode, 0)
        output = self.out / "dashboard" / "index.html"
        result = _run(
            [
                sys.executable,
                str(ROOT / season1.DASHBOARD_GENERATOR),
                "--report",
                str(self.out / "latest-report.json"),
                "--template",
                str(ROOT / season1.DASHBOARD_TEMPLATE),
                "--output",
                str(output),
            ]
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        markdown = goldens.normalise_text(output.with_name("index.md").read_text(encoding="utf-8"), self._replacements())
        goldens.check_text("season1/dashboard-index.md", markdown)
        html = goldens.normalise_text(output.read_text(encoding="utf-8"), self._replacements())
        digest = hashlib.sha256(html.encode("utf-8")).hexdigest()
        goldens.check_text("season1/dashboard-index.html.sha256", digest + "\n")

    def test_adr_evaluation_on_fixture_templates_matches_golden(self) -> None:
        self.assertEqual(self.analyzer.returncode, 0)
        result = _run(
            [
                sys.executable,
                str(ROOT / season1.ADR_RULES),
                "--adr-dir",
                str(FIXTURES / "adr-season1"),
                "--spec",
                str(self.out / "discovered-openapi.json"),
            ]
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        goldens.check_json("season1/adr-report.json", goldens.normalise(report, self._replacements()))


if __name__ == "__main__":
    unittest.main()
