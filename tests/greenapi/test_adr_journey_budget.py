"""The additive ``journey_budget`` ADR checker (P08-T02)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from greenapi import season1
from tests.greenapi import goldens

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"

REPORT = {
    "journeys": [
        {
            "id": "getQuote",
            "status": "completed",
            "metrics": {"external_calls": 2, "internal_calls": 5, "wire_bytes": 12_000, "latency_ms": 300},
            "footprint": {"carbon_g": {"value": 0.001, "low": 0.0005, "high": 0.002}},
            "signals": [
                {"kind": "n_plus_one", "confidence": "high"},
                {"kind": "over_fetching", "confidence": "medium"},
            ],
        }
    ]
}


def adr(name: str, verifies: str) -> str:
    return f"---\nadr: {name}\ntitle: Budget {name}\nstatus: accepted\ndate: 2027-01-15\nverifies:\n{verifies}---\n\n# {name}\n"


class JourneyBudgetCheckerTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.rules = season1.load_adr_rules()

    def tearDown(self):
        self._tmp.cleanup()

    def evaluate(self, verifies: str, journeys=REPORT, extra: str | None = None):
        (self.dir / "0099-budget.md").write_text(adr("0099", verifies), encoding="utf-8")
        if extra:
            (self.dir / "0098-mixed.md").write_text(adr("0098", extra), encoding="utf-8")
        return self.rules.evaluate_adrs(adr_dir=str(self.dir), spec={"paths": {}}, journeys=journeys)

    def test_pass_fail_and_not_verified(self):
        passed = self.evaluate("  - kind: journey_budget\n    journey: getQuote\n    max_calls: 10\n    max_wire_kb: 20\n")
        self.assertEqual(1, passed["summary"]["passed"])
        self.assertNotIn("verified", passed["results"][0]["checks"][0])

        failed = self.evaluate("  - kind: journey_budget\n    journey: \"*\"\n    max_calls: 5\n    forbid: [n_plus_one, over_fetching]\n")
        self.assertEqual(1, failed["summary"]["failed"])
        reason = failed["results"][0]["checks"][0]["reason"]
        self.assertIn("max_calls 7 > 5", reason)
        self.assertIn("n_plus_one", reason)
        self.assertNotIn("over_fetching", reason)  # medium confidence does not count

        unverified = self.evaluate("  - kind: journey_budget\n    journey: getQuote\n    max_calls: 1\n", journeys=None)
        result = unverified["results"][0]
        self.assertTrue(result["skipped"])
        self.assertTrue(result["ok"])
        self.assertIn("Non vérifié", result["skip_reason"])
        self.assertFalse(result["checks"][0]["verified"])
        self.assertEqual({"total": 1, "accepted": 0, "skipped": 1, "passed": 0, "failed": 0, "score_pct": 0.0}, unverified["summary"])

        absent = self.evaluate("  - kind: journey_budget\n    journey: otherJourney\n    max_calls: 1\n")
        self.assertTrue(absent["results"][0]["skipped"])

    def test_mixed_kinds_only_verifiable_checks_decide(self):
        report = self.evaluate(
            "  - kind: journey_budget\n    journey: getQuote\n    max_calls: 1\n"
            "  - kind: absent_query_param\n    path: /**\n    param: poll\n",
            journeys=None,
        )
        result = report["results"][0]
        self.assertFalse(result["skipped"])
        self.assertTrue(result["ok"])

    def test_season1_analyzer_keeps_exit_0_and_the_golden_adr_results(self):
        only_budget = self.dir / "only-budget"
        only_budget.mkdir()
        shutil.copy(ROOT / "templates" / "adr" / "0011-journey-budget.md", only_budget / "0011-journey-budget.md")
        shutil.copy(ROOT / "templates" / "adr" / "0012-batch-calls-us05.md", only_budget / "0012-batch-calls-us05.md")
        alone = subprocess.run(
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
                str(self.dir / "alone"),
                "--appname",
                "golden",
                "--adr-dir",
                str(only_budget),
                "--fail-on-adr-violation",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )
        self.assertEqual(0, alone.returncode, alone.stdout[-1500:] + alone.stderr[-1500:])
        summary = json.loads((self.dir / "alone" / "adr-report.json").read_text(encoding="utf-8"))["summary"]
        self.assertEqual((2, 0, 0), (summary["skipped"], summary["failed"], summary["accepted"]))

        adrs = self.dir / "adrs"
        shutil.copytree(FIXTURES / "adr-season1", adrs)
        shutil.copy(ROOT / "templates" / "adr" / "0011-journey-budget.md", adrs / "0011-journey-budget.md")
        out = self.dir / "out"
        analyzer = subprocess.run(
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
                str(out),
                "--appname",
                "golden",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )
        self.assertEqual(0, analyzer.returncode, analyzer.stdout[-1500:] + analyzer.stderr[-1500:])
        cli = subprocess.run(
            [sys.executable, str(ROOT / season1.ADR_RULES), "--adr-dir", str(adrs), "--spec", str(out / "discovered-openapi.json")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, cli.returncode, cli.stderr)
        report = json.loads(cli.stdout)
        golden = json.loads((ROOT / "tests" / "goldens" / "season1" / "adr-report.json").read_text(encoding="utf-8"))
        by_file = {Path(item["file"]).name: item for item in report["results"]}
        replacements = {str(adrs): "<root>/tests/fixtures/adr-season1", str(out): "<out>", str(ROOT): "<root>"}
        for expected in golden["results"]:
            name = Path(expected["file"]).name
            self.assertEqual(expected, goldens.normalise(by_file[name], replacements), name)
        budget = by_file["0011-journey-budget.md"]
        self.assertTrue(budget["skipped"])
        self.assertEqual(golden["summary"]["failed"], report["summary"]["failed"])
        self.assertEqual(golden["summary"]["passed"], report["summary"]["passed"])
        self.assertEqual(golden["summary"]["skipped"] + 1, report["summary"]["skipped"])

    def test_templates_parse(self):
        for name in ("0011-journey-budget.md", "0012-batch-calls-us05.md"):
            front, _ = self.rules.parse_front_matter((ROOT / "templates" / "adr" / name).read_text(encoding="utf-8"))
            check = front["verifies"][0]
            self.assertEqual("journey_budget", check["kind"])
            self.assertEqual("*", check["journey"])
            self.assertIn("n_plus_one", check["forbid"])


if __name__ == "__main__":
    unittest.main()
