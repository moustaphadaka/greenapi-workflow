from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class CliTests(unittest.TestCase):
    def run_cli(self, *args: str, cwd: Path = ROOT, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        env = {**os.environ, "PYTHONPATH": str(ROOT), **(env or {})}
        return subprocess.run(
            [sys.executable, "-m", "greenapi", *args],
            cwd=cwd,
            check=False,
            capture_output=True,
            text=True,
            env=env,
        )

    def test_version_command(self) -> None:
        result = self.run_cli("version")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), "0.1.0")

    def test_validates_configuration(self) -> None:
        result = self.run_cli(
            "--config",
            str(ROOT / "tests/fixtures/greenapi.yaml"),
            "config",
            "validate",
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_rejects_missing_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            result = self.run_cli(
                "--config",
                "missing.yaml",
                "config",
                "validate",
                cwd=Path(temporary_directory),
            )
        self.assertEqual(result.returncode, 5)
        self.assertIn("Cannot read configuration file", result.stderr)

    def test_rejects_unsupported_configuration_version(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "greenapi.yaml"
            config_path.write_text("version: 2\n", encoding="utf-8")
            result = self.run_cli(
                "--config",
                str(config_path),
                "config",
                "validate",
            )
        self.assertEqual(result.returncode, 5)
        self.assertIn("must be one of [1]", result.stderr)

    def test_config_show_reports_origin(self) -> None:
        result = self.run_cli(
            "--config",
            str(ROOT / "tests/fixtures/greenapi.yaml"),
            "config",
            "show",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("project.name", result.stdout)
        self.assertIn("[file:", result.stdout)

    def test_cli_contract_and_default_run_command(self) -> None:
        from greenapi.cli import _parser

        self.assertEqual(_parser().parse_args([]).command, "run")
        result = self.run_cli("--help")
        self.assertEqual(result.returncode, 0)
        for command in ("run", "init", "doctor", "prefetch", "plugins", "config", "serve"):
            self.assertIn(command, result.stdout)

    def test_plugin_list_shows_built_ins(self) -> None:
        result = self.run_cli(
            "--config",
            str(ROOT / "tests/fixtures/greenapi.yaml"),
            "plugins",
            "list",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        for line in (
            "stage:analyze origin=built-in api=1",
            "stage:record origin=built-in api=1",
            "traffic_source:manual origin=built-in api=1",
            "signal_detector:n_plus_one origin=built-in api=1",
        ):
            self.assertIn(line, result.stdout)

    def test_run_preflight_refuses_missing_files_with_exit_5(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            reports_root = Path(temporary_directory) / "reports"
            result = self.run_cli(
                "--config",
                str(ROOT / "tests/fixtures/greenapi.yaml"),
                "--run-dir",
                str(reports_root),
                "run",
                "--only",
                "endpoints",
                env={"GREENAPI_CACHE_DIR": str(Path(temporary_directory) / "cache")},
            )
            latest = json.loads((reports_root / "latest.json").read_text())
            run_dir = reports_root / latest["path"]
            manifest = json.loads((run_dir / "run.json").read_text())
            report = json.loads((run_dir / "journeys-report.json").read_text())

        self.assertEqual(result.returncode, 5, result.stderr)
        self.assertIn("journeys[getQuote].inputs", result.stderr)
        self.assertIn("Verdict: failed (exit 5)", result.stdout)
        self.assertEqual(manifest["exit_code"], 5)
        self.assertEqual(report["verdict"]["exit_code"], 5)
        self.assertIn("journeys[getQuote].inputs", report["verdict"]["reasons"][0])


if __name__ == "__main__":
    unittest.main()
