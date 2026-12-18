from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

from greenapi.arazzo.lint import lint_arazzo, ruleset_path


def stub(stdout: str = "", stderr: str = "", code: int = 0):
    calls = []

    def runner(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, code, stdout, stderr)

    return runner, calls


class LintTests(unittest.TestCase):
    def test_skipped_without_spectral(self) -> None:
        [notice] = lint_arazzo([Path("journey.arazzo.yaml")], spectral="")
        self.assertEqual(notice.status, "skipped")

    def test_findings_are_warnings(self) -> None:
        findings = [{"code": "arazzo-step-operationId", "message": "unknown operation", "path": ["workflows", 0, "steps", 1],
                     "severity": 0}]
        runner, calls = stub(json.dumps(findings), code=1)
        [notice] = lint_arazzo([Path("journey.arazzo.yaml")], spectral="spectral", runner=runner)
        self.assertEqual(notice.status, "warnings")
        self.assertEqual(notice.findings[0]["path"], "workflows/0/steps/1")
        self.assertIn("--ruleset", calls[0])
        self.assertTrue(str(calls[0][calls[0].index("--ruleset") + 1]).endswith(".spectral-arazzo.yml"))

    def test_unrecognised_version_is_not_linted(self) -> None:
        runner, _ = stub("[]", "The provided document does not match any of the registered formats [arazzo1_0]")
        [notice] = lint_arazzo([Path("journey-1.1.arazzo.yaml")], spectral="spectral", runner=runner)
        self.assertEqual(notice.status, "not-linted")

    def test_clean_document(self) -> None:
        runner, _ = stub("[]")
        self.assertEqual(lint_arazzo([Path("a.yaml")], spectral="spectral", runner=runner)[0].status, "ok")

    def test_ruleset_extends_spectral_arazzo_and_leaves_season1_ruleset_alone(self) -> None:
        text = ruleset_path().read_text()
        self.assertIn("spectral:arazzo", text)
        season1 = (Path(__file__).resolve().parents[2] / ".spectral.yml").read_text()
        self.assertNotIn("arazzo", season1)


if __name__ == "__main__":
    unittest.main()
