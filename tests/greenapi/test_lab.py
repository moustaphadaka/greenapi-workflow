"""The Lab kit (P13-T01): ``greenapi doctor --lab`` checks and ``greenapi lab check STEP``."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from greenapi import lab
from greenapi.doctor import DEFAULT_REGISTRY, CheckResult, DoctorContext
from greenapi.errors import InputError
from greenapi.lab import LabContext, check
from greenapi.observers.containers import ArtefactCache, load_versions


def signal(kind: str, rules: tuple[str, ...] = (), extension: bool = False) -> dict:
    return {
        "id": f"{kind}-1", "kind": kind, "confidence": "high", "assessable": True, "extension": extension,
        "anchors": [{"rule": rule, "title": "t", "relation": "related", "source": "s"} for rule in rules],
        "evidence": {}, "savings": {}, "recommendation": "",
    }


def journey(*, signals=(), budget="failed", simulation=None, status="completed", failing=("max_calls",)) -> dict:
    entry = {
        "id": "getQuote", "status": status, "metrics": {"external_calls": 5, "internal_calls": 7},
        "signals": list(signals),
        "budget": {"status": budget, "rules": [{"rule": rule, "status": "failed"} for rule in failing] if budget == "failed" else []},
    }
    if simulation is not None:
        entry["simulation"] = simulation
    return entry


class History:
    """Writes run folders and index.json the way the run store does."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.count = 0

    def add(self, *, profile="demo", exit_code=3, journeys=(), stages=("analyze",), fallback=False) -> str:
        self.count += 1
        run_id = f"20270301-0900{self.count:02d}-{profile}"
        folder = self.root / "runs" / run_id
        folder.mkdir(parents=True)
        manifest = {"run": {"id": run_id, "profile": profile}, "exit_code": exit_code, "fallback": fallback,
                    "stages": {name: {"status": "ok"} for name in stages}}
        report = {"run": {"id": run_id, "profile": profile, "fallback": fallback}, "journeys": list(journeys)}
        (folder / "run.json").write_text(json.dumps(manifest), encoding="utf-8")
        (folder / "journeys-report.json").write_text(json.dumps(report), encoding="utf-8")
        index_path = self.root / "index.json"
        index = json.loads(index_path.read_text()) if index_path.is_file() else {"schema": "greenapi.run-index/v1", "runs": []}
        index["runs"].append({"id": run_id, "profile": profile})
        index_path.write_text(json.dumps(index), encoding="utf-8")
        return run_id


BASELINE_SIGNALS = (
    signal("n_plus_one", ("US05",)),
    signal("over_fetching", ("US04", "DE08")),
    signal("polling", ("AR01",)),
    signal("parallelisable_sequential", extension=True),
)


class CheckpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.history = History(self.root / "reports")
        self.context = LabContext(reports_root=self.root / "reports", search=[self.root])

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_unknown_step(self) -> None:
        for step in ("7", "x", "-1"):
            with self.assertRaises(InputError):
                check(step, self.context)
        self.assertEqual(check("step-1", self.context).status, "fail")

    def test_step_1_first_journey_report(self) -> None:
        result = check(1, self.context)
        self.assertEqual((result.status, result.exit_code), ("fail", 5))
        self.history.add(journeys=[journey(status="failed")])
        self.assertEqual(check(1, self.context).status, "fail")
        self.history.add(journeys=[journey(signals=BASELINE_SIGNALS)])
        result = check(1, self.context)
        self.assertEqual(result.status, "pass", result.message)
        self.assertIn("5 external and 7 internal calls, 4 signals", result.message)

    def test_step_2_annotated_signal_list(self) -> None:
        self.history.add(journeys=[journey(signals=BASELINE_SIGNALS)])
        result = check(2, self.context)
        self.assertEqual(result.status, "fail")
        self.assertIn("signals.md", result.fix)
        annotations = self.root / "signals.md"
        annotations.write_text(
            "- Appels N+1 : US05 (Choose the correct API based on use case)\n"
            "- over_fetching: on lit trois champs sur 200 Ko\n"
            "- Polling : AR01 Use Event Driven Architecture\n",
            encoding="utf-8",
        )
        result = check(2, self.context)
        self.assertEqual(result.status, "fail")
        self.assertIn("over_fetching names no rule (expected US04 or DE08)", result.message)
        self.assertIn("parallelisable_sequential is not listed", result.message)
        annotations.write_text(
            "- Appels N+1 : US05\n"
            "- over_fetching : DE08 (fields)\n"
            "- Polling : AR01\n"
            "- Appels séquentiels parallélisables : analyzer extension\n",
            encoding="utf-8",
        )
        result = check(2, self.context)
        self.assertEqual(result.status, "pass", result.message)
        elsewhere = self.root / "notes.md"
        elsewhere.write_text(annotations.read_text(encoding="utf-8"), encoding="utf-8")
        annotations.unlink()
        self.assertEqual(check(2, LabContext(reports_root=self.root / "reports", signals_file=elsewhere)).status, "pass")

    def test_step_3_simulated_delta(self) -> None:
        self.history.add(journeys=[journey(signals=BASELINE_SIGNALS)])
        self.assertEqual(check(3, self.context).status, "fail")
        self.history.add(journeys=[journey(simulation={"label": "simulated on mocks", "delta": {"calls": -3, "wire_bytes": -202000}})],
                         stages=("analyze", "simulate"))
        result = check(3, self.context)
        self.assertEqual(result.status, "pass", result.message)
        self.assertIn("-3 calls", result.message)

    def test_step_4_budget_respected(self) -> None:
        self.history.add(journeys=[journey(signals=BASELINE_SIGNALS, failing=("max_calls", "max_wire_kb"))])
        result = check(4, self.context)
        self.assertEqual(result.status, "fail")
        self.assertIn("max_calls, max_wire_kb", result.message)
        self.history.add(journeys=[journey(budget="passed")], fallback=True, exit_code=0)
        self.assertEqual(check(4, self.context).status, "fail", "a fallback run never validates a checkpoint")
        self.history.add(journeys=[journey(budget="passed")], exit_code=0)
        self.assertEqual(check(4, self.context).status, "pass")

    def test_step_5_ci_pair(self) -> None:
        self.history.add(profile="demo", exit_code=3, journeys=[journey()])
        self.history.add(profile="demo", exit_code=0, journeys=[journey(budget="passed")])
        self.assertEqual(check(5, self.context).status, "fail")
        self.history.add(profile="ci", exit_code=0, journeys=[journey(budget="passed")])
        self.history.add(profile="ci", exit_code=3, journeys=[journey()])
        result = check(5, self.context)
        self.assertEqual(result.status, "fail", "the passing run must come after the failing one")
        self.assertIn("safety.allow_writes=true", result.fix)
        self.history.add(profile="ci", exit_code=0, journeys=[journey(budget="passed")])
        self.assertEqual(check(5, self.context).status, "pass")

    def test_step_6_polling_gone(self) -> None:
        self.history.add(journeys=[journey(signals=(signal("n_plus_one", ("US05",)),))])
        result = check(6, self.context)
        self.assertEqual(result.status, "fail")
        self.assertIn("no earlier run shows the polling signal", result.message)
        self.history.add(journeys=[journey(signals=BASELINE_SIGNALS)])
        self.assertIn("still shows the polling signal", check(6, self.context).message)
        self.history.add(journeys=[journey(budget="passed")], exit_code=0)
        self.assertEqual(check(6, self.context).status, "pass")

    def test_step_0_is_the_lab_doctor(self) -> None:
        context = LabContext(reports_root=self.root, doctor=lambda: [CheckResult("python", "pass", "ok"),
                                                                      CheckResult("offline bundle", "warn", "w")])
        result = check(0, context)
        self.assertEqual(result.status, "pass")
        self.assertIn("Environnement prêt", result.message)
        context = LabContext(reports_root=self.root, doctor=lambda: [CheckResult("container runtime", "fail", "none")])
        result = check(0, context)
        self.assertEqual((result.status, result.exit_code), ("fail", 6))
        self.assertIn("container runtime", result.message)


def completed(stdout: str = "", returncode: int = 0) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr="")


class LabDoctorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.cache = ArtefactCache(self.root / "cache", load_versions())

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def context(self, **values) -> DoctorContext:
        values.setdefault("which", lambda name: None)
        values.setdefault("runtime", None)
        return DoctorContext(config={"services": {}}, lab=True, cache=self.cache, **values)

    def test_lab_checks_run_only_with_lab(self) -> None:
        names = DEFAULT_REGISTRY.names()
        for name in ("lab sample", "offline bundle", "lab repository", "orchestrator build"):
            self.assertIn(name, names)
        plain = DEFAULT_REGISTRY.run(DoctorContext(config={"services": {}}, which=lambda name: None, runtime=None, cache=self.cache))
        self.assertNotIn("offline bundle", [result.name for result in plain])

    def test_offline_bundle(self) -> None:
        self.assertEqual(lab.check_offline_bundle(self.context()).status, "warn")
        self.cache.save_state({"schema": "greenapi.cache-state/v1", "images": {},
                               "bundle": {"imported_at": "2027-04-07T08:00:00Z", "images": ["collector", "microcks"], "files": ["fallback"]}})
        result = lab.check_offline_bundle(self.context())
        self.assertEqual(result.status, "pass")
        self.assertIn("2 images, files: fallback", result.message)

    def test_lab_repository(self) -> None:
        self.assertEqual(lab.check_lab_repository(self.context()).status, "warn")  # no git

        def runner(command, **kwargs):
            if "rev-parse" in command:
                return completed("/lab\n")
            return completed("lab/step-1\nlab/step-2\norigin/lab/step-3\norigin/lab/step-4\norigin/lab/step-5\norigin/HEAD\n")

        result = lab.check_lab_repository(self.context(which=lambda name: "/usr/bin/git", runner=runner))
        self.assertEqual(result.status, "warn")
        self.assertIn("lab/step-6", result.message)

        def complete(command, **kwargs):
            if "rev-parse" in command:
                return completed("/lab\n")
            return completed("\n".join(f"origin/lab/step-{step}" for step in range(1, 7)) + "\n")

        self.assertEqual(lab.check_lab_repository(self.context(which=lambda name: "/usr/bin/git", runner=complete)).status, "pass")
        not_a_clone = lambda command, **kwargs: completed("", 128)  # noqa: E731
        result = lab.check_lab_repository(self.context(which=lambda name: "/usr/bin/git", runner=not_a_clone))
        self.assertIn("git clone greenapi-lab.bundle", result.fix)

    def test_orchestrator_build(self) -> None:
        sample = self.root / "repo" / "samples" / "journey-demo" / "orchestrator"
        sample.mkdir(parents=True)
        (sample / "pom.xml").write_text("<project><parent><artifactId>spring-boot-starter-parent</artifactId>"
                                        "<version>3.5.16</version></parent></project>", encoding="utf-8")
        with mock.patch.object(lab, "lab_root", return_value=self.root / "repo"):
            result = lab.check_orchestrator_build(self.context())
            self.assertEqual(result.status, "warn")
            self.assertIn("greenapi demo --twin", result.fix)
            home = self.root / "home"
            (home / ".m2" / "repository" / "org" / "springframework" / "boot" / "spring-boot-starter-parent" / "3.5.16").mkdir(parents=True)
            tools = lambda name: f"/usr/bin/{name}" if name in ("java", "mvn") else None  # noqa: E731
            result = lab.check_orchestrator_build(self.context(which=tools, environ={"HOME": str(home)}))
            self.assertEqual(result.status, "pass")
            self.assertIn("Spring Boot 3.5.16", result.message)
            jar = sample / "target" / "quote-orchestrator.jar"
            jar.parent.mkdir()
            jar.write_bytes(b"PK")
            result = lab.check_orchestrator_build(self.context(which=tools, environ={}))
            self.assertIn("orchestrator built", result.message)

    def test_spring_boot_version_of_the_demo(self) -> None:
        pom = Path(__file__).resolve().parents[2] / "samples" / "journey-demo" / "orchestrator" / "pom.xml"
        self.assertEqual(lab.spring_boot_version(pom), "3.5.16")


class LabCommandTests(unittest.TestCase):
    def test_lab_check_reads_the_history_given_by_run_dir(self) -> None:
        import os
        import sys

        root_dir = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as scratch:
            history = History(Path(scratch) / "reports")
            environment = {**os.environ, "PYTHONPATH": str(root_dir)}
            command = [sys.executable, "-m", "greenapi", "--profile", "lab", "--run-dir", str(Path(scratch) / "reports")]
            result = subprocess.run([*command, "lab", "check", "1"], capture_output=True, text=True, cwd=scratch,
                                    env=environment, timeout=60)
            self.assertEqual(result.returncode, 5, result.stderr)
            self.assertIn("fix: Run 'greenapi run'", result.stdout)
            history.add(journeys=[journey(signals=BASELINE_SIGNALS)])
            result = subprocess.run([*command, "--json", "lab", "check", "1"], capture_output=True, text=True, cwd=scratch,
                                    env=environment, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(result.stdout)
            self.assertEqual((payload["status"], payload["exit_code"]), ("pass", 0))
            result = subprocess.run([*command, "lab", "check", "seven"], capture_output=True, text=True, cwd=scratch,
                                    env=environment, timeout=60)
            self.assertEqual(result.returncode, 5)


if __name__ == "__main__":
    unittest.main()
