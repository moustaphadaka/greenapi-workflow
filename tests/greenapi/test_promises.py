"""Devoxx promise register and its checker (P12-T03, FR-029, PRM-28).

Drift on an edited quote, each exit code, and no file written without --write.
The release mode runs real pytest processes on a small throw-away repository.
"""

from __future__ import annotations

import importlib.util
import io
import shutil
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "check-devoxx-promises.py"


def _load_checker():
    spec = importlib.util.spec_from_file_location("check_devoxx_promises", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


checker = _load_checker()

CFP_FR = textwrap.dedent(
    """\
    # Une proposition

    Passer de l'endpoint au **parcours** comme `unité` de mesure.

    > Une commande,\u00a0un parcours
    > métier, un verdict.
    """
)
CFP_EN = "# A proposal\n\nOne command, one journey, one verdict.\n"
DIAGRAM = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
    '<text x="1" y="1">✗ budget dépassé</text>'
    '<text x="1" y="2" font-weight="700">✓ budget respecté</text>'
    "</svg>"
)


def _register(**changes) -> dict:
    promises = [
        {
            "id": "PRM-01",
            "promise": "The journey is the unit",
            "quotes": ["Passer de l'endpoint au parcours comme unité de mesure"],
            "formats": ["C", "T"],
            "requirements": ["FR-012"],
            "tasks": ["P06-T01"],
            "artefacts": ["tool.py"],
            "verification": [{"test": "tests/test_ok.py::OkTest::test_ok"}],
            "status": "verified",
        },
        {
            "id": "PRM-02",
            "promise": "One command, one verdict",
            "quotes": ["Une commande, un parcours métier, un verdict.", "One command, one journey"],
            "formats": ["T"],
            "requirements": ["FR-001"],
            "tasks": ["P10-T01"],
            "artefacts": [],
            "verification": [{"command": "python -c \"import sys; sys.exit(3)\"", "exit": 3}],
            "status": "verified",
        },
        {
            "id": "PRM-03",
            "promise": "Budget respected",
            "quotes": ["✗ budget dépassé ✓ budget respecté"],
            "formats": ["G"],
            "requirements": ["FR-018"],
            "tasks": ["P08-T01"],
            "artefacts": [],
            "status": "not-applicable",
            "reason": "cut-line",
            "approval": {"by": "the speakers", "date": "2027-03-01"},
        },
    ]
    for key, value in changes.items():
        index, field = key.split("__")
        entry = promises[int(index)]
        if value is None:
            entry.pop(field, None)
        else:
            entry[field] = value
    return {
        "schema": "greenapi.promises/v1",
        "sources": ["devoxx-france-2027.md", "devoxx-france-2027.en.md", "03-architecture.svg"],
        "promises": promises,
    }


class _Repository:
    """A throw-away repository with the CFP under docs/cfp/ and a diagram under
    docs/cfp/diagrams/, a register, one artefact and three small tests."""

    def __init__(self, folder: Path):
        self.root = folder
        cfp = folder / "docs" / "cfp"
        (cfp / "diagrams").mkdir(parents=True)
        (cfp / "devoxx-france-2027.md").write_text(CFP_FR, encoding="utf-8")
        (cfp / "devoxx-france-2027.en.md").write_text(CFP_EN, encoding="utf-8")
        (cfp / "diagrams" / "03-architecture.svg").write_text(DIAGRAM, encoding="utf-8")
        (folder / "tool.py").write_text("VALUE = 1\n", encoding="utf-8")
        tests = folder / "tests"
        tests.mkdir()
        (tests / "test_ok.py").write_text(
            "import unittest\n\nclass OkTest(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n",
            encoding="utf-8",
        )
        (tests / "test_bad.py").write_text(
            "import unittest\n\nclass BadTest(unittest.TestCase):\n    def test_bad(self):\n"
            "        with self.subTest(case=1):\n            self.assertEqual(1, 2)\n",
            encoding="utf-8",
        )
        (tests / "test_skip.py").write_text(
            "import unittest\n\nclass SkipTest(unittest.TestCase):\n    @unittest.skip('needs java')\n"
            "    def test_skipped(self):\n        pass\n",
            encoding="utf-8",
        )
        self.write_register(_register())

    @property
    def matrix(self) -> Path:
        return self.root / "docs" / "devoxx" / "promises.md"

    def write_register(self, document: dict) -> None:
        path = self.root / "docs" / "devoxx" / "promises.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(document, allow_unicode=True, sort_keys=False), encoding="utf-8")

    def check(self, *options: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        code = checker.main(["--root", str(self.root), "--timeout", "300", *options], stdout=out, stderr=err)
        return code, out.getvalue(), err.getvalue()


class CheckerTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="greenapi-promises-test-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.repo = _Repository(self.folder)

    def test_default_mode_checks_quotes_and_artefacts_and_prints_the_matrix(self):
        code, out, err = self.repo.check()
        self.assertEqual(code, 0, err)
        self.assertIn("| **PRM-01** The journey is the unit |", out)
        rows = {line.split("**")[1]: line for line in out.splitlines() if line.startswith("| **PRM-")}
        self.assertIn("devoxx-france-2027.md", rows["PRM-01"])
        self.assertIn("devoxx-france-2027.en.md, devoxx-france-2027.md", rows["PRM-02"])
        self.assertIn("03-architecture.svg", rows["PRM-03"])
        self.assertNotIn("Result", out)
        self.assertIn("* PRM-03: cut-line, approved by the speakers on 2027-03-01", out)
        self.assertIn("3 promises, 0 drift", err)

    def test_drift_is_exit_2(self):
        with self.subTest("the CFP changed"):
            text = CFP_FR.replace("unité` de mesure", "unité` de compte")
            (self.folder / "docs" / "cfp" / "devoxx-france-2027.md").write_text(text, encoding="utf-8")
            code, out, err = self.repo.check()
            self.assertEqual(code, 2)
            self.assertIn("PRM-01 quote: \"Passer de l'endpoint au parcours comme unité de mesure\" no longer appears", err)
            self.assertIn("| not found |", out)
            (self.folder / "docs" / "cfp" / "devoxx-france-2027.md").write_text(CFP_FR, encoding="utf-8")
        with self.subTest("the register's quote was edited"):
            self.repo.write_register(_register(**{"2__quotes": ["✗ budget dépassé, ✓ budget respecté"]}))
            code, _, err = self.repo.check()
            self.assertEqual(code, 2)
            self.assertIn("PRM-03 quote", err)
        with self.subTest("a source is gone"):
            self.repo.write_register(_register())
            (self.folder / "docs" / "cfp" / "devoxx-france-2027.en.md").unlink()
            code, _, err = self.repo.check()
            self.assertEqual(code, 2)
            self.assertIn("devoxx-france-2027.en.md is in neither docs/cfp/", err)
            self.assertIn("PRM-02 quote: 'One command, one journey'", err)

    def test_missing_artefacts_tests_and_broken_rules_are_drift(self):
        cases = {
            "artefact": ({"0__artefacts": ["tool.py", "missing.py"]}, "PRM-01 artefact: missing.py does not exist"),
            "test file": ({"0__verification": [{"test": "tests/test_gone.py::GoneTest::test_x"}]}, "tests/test_gone.py does not exist"),
            "test name": ({"0__verification": [{"test": "tests/test_ok.py::OkTest::test_renamed"}]}, "test_renamed is not defined"),
            "status": ({"0__status": "done"}, "status must be one of"),
            "reason": ({"2__reason": "too-hard"}, "not-applicable needs a reason among"),
            "approval": ({"2__approval": None}, "not-applicable needs the user's approval"),
            "approval date": ({"2__approval": {"by": "the speakers", "date": "soon"}}, "not-applicable needs the user's approval"),
            "reason elsewhere": ({"0__reason": "cut-line"}, "reason and approval belong to not-applicable entries only"),
            "verification": ({"1__verification": [{"command": "true"}]}, "either {test} or {command, exit}"),
            "format": ({"0__formats": ["X"]}, "formats must be taken from"),
            "unknown key": ({"0__artifacts": ["tool.py"]}, "unknown key 'artifacts'"),
            "id gap": ({"2__id": "PRM-04"}, "missing PRM-03"),
        }
        for label, (changes, message) in cases.items():
            with self.subTest(label):
                self.repo.write_register(_register(**changes))
                code, _, err = self.repo.check()
                self.assertEqual(code, 2, err)
                self.assertIn(message, err)

    def test_release_runs_verifications_and_fails_while_a_promise_is_unverified(self):
        with self.subTest("all verified, one approved not-applicable"):
            code, out, err = self.repo.check("--release")
            self.assertEqual(code, 0, err)
            self.assertIn("PRM-03 not applicable: cut-line, approved by the speakers on 2027-03-01", err)
            self.assertIn("| Result |", out)
            self.assertIn("3 verified or not applicable, 0 unverified", err)
        unverified = {
            "status below verified": ({"0__status": "implemented"}, "PRM-01 unverified: status is implemented"),
            "failing subtest": (
                {"0__verification": [{"test": "tests/test_bad.py::BadTest::test_bad"}]},
                "PRM-01 unverified: tests/test_bad.py::BadTest::test_bad (failed)",
            ),
            "skipped test": (
                {"0__verification": [{"test": "tests/test_skip.py::SkipTest::test_skipped"}]},
                "PRM-01 unverified: tests/test_skip.py::SkipTest::test_skipped (skipped)",
            ),
            "wrong exit code": (
                {"1__verification": [{"command": "python -c \"import sys; sys.exit(3)\"", "exit": 0}]},
                "(exit 3, expected 0)",
            ),
        }
        for label, (changes, message) in unverified.items():
            with self.subTest(label):
                self.repo.write_register(_register(**changes))
                code, _, err = self.repo.check("--release")
                self.assertEqual(code, 1, err)
                self.assertIn(message, err)
        with self.subTest("drift wins and nothing runs"):
            self.repo.write_register(_register(**{"0__quotes": ["absent du texte"]}))
            code, _, err = self.repo.check("--release")
            self.assertEqual(code, 2)
            self.assertIn("release check skipped", err)

    def test_no_file_is_written_without_write(self):
        for options in ((), ("--release",)):
            with self.subTest(options=options):
                code, out, _ = self.repo.check(*options)
                self.assertEqual(code, 0)
                self.assertTrue(out.startswith("# Devoxx France 2027 promise matrix"))
                self.assertFalse(self.repo.matrix.exists())
        code, out, _ = self.repo.check("--write")
        self.assertEqual(code, 0)
        self.assertEqual(out, "wrote docs/devoxx/promises.md\n")
        written = self.repo.matrix.read_text(encoding="utf-8")
        self.assertTrue(written.startswith("# Devoxx France 2027 promise matrix"))
        _, printed, _ = self.repo.check()
        self.assertEqual(written, printed)
        with self.subTest("drift leaves the matrix alone"):
            self.repo.matrix.write_text("kept\n", encoding="utf-8")
            self.repo.write_register(_register(**{"0__quotes": ["absent du texte"]}))
            code, _, err = self.repo.check("--write")
            self.assertEqual(code, 2)
            self.assertIn("not written", err)
            self.assertEqual(self.repo.matrix.read_text(encoding="utf-8"), "kept\n")


class NormalisationTests(unittest.TestCase):
    def test_spaces_emphasis_and_code_marks(self):
        self.assertEqual(
            checker.normalise("Une\u00a0commande,\u202fun  **parcours**\n`métier`"),
            "Une commande, un parcours métier",
        )

    def test_diagram_lines_read_as_one_text(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "d.svg"
            path.write_text(DIAGRAM, encoding="utf-8")
            self.assertEqual(checker.svg_text(path), "✗ budget dépassé ✓ budget respecté")


class CommittedRegisterTests(unittest.TestCase):
    def test_committed_register_matches_the_cfp_and_the_repository(self):
        out, err = io.StringIO(), io.StringIO()
        code = checker.main([], stdout=out, stderr=err)
        self.assertEqual(code, 0, err.getvalue())
        document = yaml.safe_load((REPO / "docs" / "devoxx" / "promises.yaml").read_text(encoding="utf-8"))
        ids = [entry["id"] for entry in document["promises"]]
        self.assertEqual(ids, [f"PRM-{number:02d}" for number in range(1, 37)])
        spike_gated = {"PRM-08", "PRM-09", "PRM-23", "PRM-30"}
        statuses = {entry["id"]: entry["status"] for entry in document["promises"]}
        for promise in spike_gated | {"PRM-27"}:
            self.assertIn(statuses[promise], ("planned", "spike-confirmed", "not-applicable"), promise)
        self.assertNotIn("verified", statuses.values(), "only a release run on real services sets verified")

    def test_committed_matrix_is_current(self):
        out = io.StringIO()
        checker.main([], stdout=out, stderr=io.StringIO())
        committed = (REPO / "docs" / "devoxx" / "promises.md").read_text(encoding="utf-8")
        self.assertEqual(committed, out.getvalue(), "run: python scripts/check-devoxx-promises.py --write")


if __name__ == "__main__":
    unittest.main()
