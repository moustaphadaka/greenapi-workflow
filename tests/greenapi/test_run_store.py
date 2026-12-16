from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from greenapi.config import load_config
from greenapi.plugins import StageResult
from greenapi.run_store import RunStoreError, create_run_directory

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_CONFIG = ROOT / "tests/fixtures/greenapi.yaml"
RUN_START = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)


class RunStoreTests(unittest.TestCase):
    def test_creates_contract_files_history_and_latest_pointer(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            temporary_path = Path(temporary_directory)
            reports_root = temporary_path / "reports" / "greenapi"
            config_path = temporary_path / "greenapi.yaml"
            config_path.write_text(
                "version: 1\ntarget:\n  auth:\n    bearer_env: DEPLOY_TOKEN\n",
                encoding="utf-8",
            )
            run = create_run_directory(
                reports_root,
                load_config(config_path),
                tool_version="0.1.0",
                timestamp=RUN_START,
            )

            self.assertTrue((run.path / "endpoints").is_dir())
            self.assertTrue((run.path / "recordings").is_dir())
            self.assertTrue(run.report_path.is_file())
            self.assertEqual(
                json.loads((reports_root / "latest.json").read_text())["run_id"],
                run.run_id,
            )
            history = json.loads((reports_root / "index.json").read_text())
            self.assertEqual(history["runs"][0]["id"], run.run_id)
            manifest = json.loads(run.manifest_path.read_text())
            self.assertEqual(
                manifest["config"]["target"]["auth"]["bearer_env"],
                "<redacted>",
            )
            report = json.loads(run.report_path.read_text())
            self.assertEqual(report["methodology"]["carbon_intensity_g_per_kwh"], {})

    def test_records_stage_and_removes_raw_data_after_success(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            run = create_run_directory(
                Path(temporary_directory) / "reports",
                load_config(EXAMPLE_CONFIG),
                tool_version="0.1.0",
                timestamp=RUN_START,
            )
            (run.path / "recordings" / "journey.har").write_text("{}")
            (run.path / "traces" / "trace.jsonl").write_text("{}")
            run.record_stage(
                "record",
                StageResult("ok", "Recording complete", "greenapi replay"),
                started_at=RUN_START + timedelta(seconds=2),
                ended_at=RUN_START + timedelta(seconds=5),
            )

            run.finalize(0, ended_at=RUN_START + timedelta(seconds=10))

            manifest = json.loads(run.manifest_path.read_text())
            self.assertEqual(manifest["stages"]["record"]["duration_s"], 3)
            self.assertEqual(manifest["exit_code"], 0)
            report = json.loads(run.report_path.read_text())
            self.assertEqual(report["verdict"]["status"], "passed")
            self.assertFalse((run.path / "recordings").exists())
            self.assertFalse((run.path / "traces").exists())

    def test_keeps_raw_data_after_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            run = create_run_directory(
                Path(temporary_directory) / "reports",
                load_config(EXAMPLE_CONFIG),
                tool_version="0.1.0",
                timestamp=RUN_START,
            )
            recording = run.path / "recordings" / "journey.har"
            recording.write_text("{}")

            run.finalize(3, ended_at=RUN_START + timedelta(seconds=1))

            self.assertTrue(recording.is_file())
            report = json.loads(run.report_path.read_text())
            self.assertEqual(report["verdict"]["exit_code"], 3)

    def test_keep_recordings_configuration_retains_successful_run_raw_data(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            config_path = Path(temporary_directory) / "greenapi.yaml"
            config_path.write_text(
                "version: 1\nsafety:\n  keep_recordings: true\n",
                encoding="utf-8",
            )
            run = create_run_directory(
                Path(temporary_directory) / "reports",
                load_config(config_path),
                tool_version="0.1.0",
                timestamp=RUN_START,
            )
            recording = run.path / "recordings" / "journey.har"
            recording.write_text("{}")

            run.finalize(0, ended_at=RUN_START + timedelta(seconds=1))

            self.assertTrue(recording.is_file())

    def test_refuses_to_overwrite_a_run_with_the_same_id(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            reports_root = Path(temporary_directory) / "reports"
            config = load_config(EXAMPLE_CONFIG)
            create_run_directory(
                reports_root,
                config,
                tool_version="0.1.0",
                timestamp=RUN_START,
            )
            with self.assertRaisesRegex(RunStoreError, "already exists"):
                create_run_directory(
                    reports_root,
                    config,
                    tool_version="0.1.0",
                    timestamp=RUN_START,
                )


if __name__ == "__main__":
    unittest.main()
