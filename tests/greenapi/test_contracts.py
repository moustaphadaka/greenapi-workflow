from __future__ import annotations

import json
import unittest
from importlib.resources import files
from pathlib import Path

from greenapi.schema import validate_schema

ROOT = Path(__file__).resolve().parents[2]


class ReportContractTests(unittest.TestCase):
    def test_journeys_report_fixture_matches_published_schema(self) -> None:
        schema_path = files("greenapi.resources").joinpath(
            "journeys-report.schema.json"
        )
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        report = json.loads(
            (ROOT / "tests/fixtures/journeys-report.json").read_text(
                encoding="utf-8"
            )
        )

        self.assertEqual(validate_schema(report, schema), [])

    def test_report_schema_rejects_missing_required_metric(self) -> None:
        schema = json.loads(
            files("greenapi.resources")
            .joinpath("journeys-report.schema.json")
            .read_text(encoding="utf-8")
        )
        report = json.loads(
            (ROOT / "tests/fixtures/journeys-report.json").read_text(
                encoding="utf-8"
            )
        )
        del report["journeys"][0]["metrics"]["wire_bytes"]

        errors = validate_schema(report, schema)

        self.assertTrue(
            any("metrics.wire_bytes is required" in error for error in errors)
        )
