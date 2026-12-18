"""``greenapi demo``: the talks' cuts, resume points and fallback reports (P11-T03).

Each cut is played on the Python twin of the orchestrator, with the
dependencies mocked by the in-process fake of Microcks: no container, no
network beyond loopback. A copy of the demo folder keeps the repository
clean (``--make-fallback`` writes next to the demo configuration).
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from greenapi.demo import (
    CUTS,
    DemoSettings,
    cue_sheet,
    install_fallback,
    make_fallback,
    play,
    resumed_position,
    runs_for,
    timeline,
    use_twin,
)
from greenapi.errors import InputError
from greenapi.lab import LabContext
from greenapi.lab import check as lab_check
from greenapi.pipeline import STAGE_ORDER
from greenapi.ports import free_port
from greenapi.run_store import prune_runs
from greenapi.runtime import Hooks
from tests.greenapi.fake_microcks import FakeMicrocks

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "samples" / "journey-demo"


def index_runs(reports: Path) -> list[dict]:
    return json.loads((reports / "index.json").read_text(encoding="utf-8"))["runs"]


class Prompt:
    """Stands for the speaker pressing Enter; raises Ctrl+C at a chosen pause."""

    def __init__(self, interrupt_at: int | None = None) -> None:
        self.calls = 0
        self.interrupt_at = interrupt_at

    def __call__(self, text: str) -> str:
        self.calls += 1
        if self.interrupt_at is not None and self.calls == self.interrupt_at:
            raise KeyboardInterrupt
        return ""


class CutDataTests(unittest.TestCase):
    """The cuts follow the CFP timings (devoxx-france-2027.md, "Déroulé")."""

    def test_totals_match_the_cfp(self) -> None:
        self.assertEqual(timeline(CUTS["conf"])[-1][1], 45)
        self.assertEqual(timeline(CUTS["tia"])[-1][1], 30)
        self.assertEqual(timeline(CUTS["lab"], "3h")[-1][1], 180)
        self.assertEqual(timeline(CUTS["lab"], "2h")[-1][1], 110)  # 1 h 50 + 10 min of margin
        self.assertEqual(CUTS["lab"].minutes_2h, 110)

    def test_talks_follow_the_seven_step_arc(self) -> None:
        for name in ("conf", "tia"):
            baseline, fixed = runs_for(CUTS[name])
            self.assertEqual([segment.title for segment in baseline.segments],
                             ["Enregistrer", "Mocker et modéliser", "Rejouer et analyser", "Simuler", "Bloquer en CI"])
            self.assertEqual(baseline.stages, tuple(STAGE_ORDER))
            self.assertEqual((baseline.expect_exit, fixed.expect_exit), (3, 0))
            self.assertEqual((fixed.variant, fixed.events), ("optimise", True))

    def test_lab_variants(self) -> None:
        three = runs_for(CUTS["lab"], "3h")
        two = runs_for(CUTS["lab"], "2h")
        self.assertEqual([run.label for run in three], ["depart", "corrige", "evenements"])
        self.assertEqual([run.label for run in two], ["depart", "corrige"])
        self.assertIn("Pause", [segment.title for segment in three[0].segments])
        self.assertNotIn("Pause", [segment.title for segment in two[0].segments])
        steps = [segment.check_step for _, _, segment, _ in timeline(CUTS["lab"], "3h") if segment.checkpoint]
        self.assertEqual(steps, [0, 1, 2, 3, 4, 5, 6])
        for cut in CUTS.values():
            for run in cut.runs:
                for segment in run.segments:
                    if segment.minutes_2h == 0:
                        self.assertFalse(segment.stages, "only a slot without stages can be dropped")

    def test_season_one_is_only_the_endpoints_panel(self) -> None:
        # PRM-33: nothing from 2026 is replayed; the endpoints stage only feeds one panel.
        for cut in CUTS.values():
            for _, _, segment, _ in timeline(cut):
                self.assertNotIn("green-api-auto-discover", segment.show)
        self.assertIn("panneau « endpoints verts »", CUTS["conf"].runs[0].segments[0].show)

    def test_cue_sheets_are_committed_and_current(self) -> None:
        for name in CUTS:
            committed = (DEMO / "cue-sheets" / f"{name}.md").read_text(encoding="utf-8")
            self.assertEqual(committed, cue_sheet(name), f"regenerate with: greenapi demo --cut {name} --cue-sheet")
        lab = cue_sheet("lab")
        self.assertIn("`greenapi lab check 6`", lab)
        self.assertIn("| 65–75 min | — | Pause |", lab)
        self.assertIn("`--from simulate`", cue_sheet("tia"))

    def test_target_choice(self) -> None:
        settings = DemoSettings(config_path=DEMO / "greenapi.yaml")
        with tempfile.TemporaryDirectory() as scratch:
            self.assertTrue(use_twin(settings, Path(scratch), which=lambda name: "/usr/bin/java"))
            jar = Path(scratch) / "orchestrator" / "target" / "quote-orchestrator.jar"
            jar.parent.mkdir(parents=True)
            jar.write_bytes(b"PK")
            self.assertFalse(use_twin(settings, Path(scratch), which=lambda name: "/usr/bin/java"))
            self.assertTrue(use_twin(settings, Path(scratch), which=lambda name: None))
            self.assertFalse(use_twin(DemoSettings(config_path=DEMO / "greenapi.yaml", twin=False), Path(scratch)))

    def test_resumed_position_reads_the_variant_and_the_client(self) -> None:
        runs = runs_for(CUTS["lab"])
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch)
            for variant, command, expected in (("baseline", "python play_journey.py", 0),
                                               ("optimise", "python play_journey.py", 1),
                                               ("optimise", "python play_journey.py --events", 2)):
                (folder / "run.json").write_text(json.dumps({"config": {
                    "target": {"start": {"env": {"QUOTE_VARIANT": variant}}}, "record": {"command": command}}}))
                self.assertEqual(resumed_position(runs, folder), expected)
            (folder / "run.json").write_text("{")
            self.assertEqual(resumed_position(runs, folder), 0)


class DemoPlayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temporary = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temporary.name)
        cls.demo = cls.root / "journey-demo"
        shutil.copytree(DEMO, cls.demo, ignore=shutil.ignore_patterns("target", "fallback", "__pycache__"))
        cls.microcks = FakeMicrocks().start()
        cls.cache = os.environ.get("GREENAPI_CACHE_DIR")
        os.environ["GREENAPI_CACHE_DIR"] = str(cls.root / "cache")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.microcks.stop()
        if cls.cache is None:
            os.environ.pop("GREENAPI_CACHE_DIR", None)
        else:
            os.environ["GREENAPI_CACHE_DIR"] = cls.cache
        cls.temporary.cleanup()

    def setUp(self) -> None:
        self.reports = Path(tempfile.mkdtemp(dir=self.root, prefix="reports-"))
        self.hooks = Hooks(start_microcks=lambda runtime: self.microcks.base_url, trace_flush_s=0)

    def settings(self, *extra: str) -> DemoSettings:
        port = free_port()
        return DemoSettings(
            config_path=self.demo / "greenapi.yaml",
            twin=True,
            environment={},
            set_values=[
                f"target.url=http://127.0.0.1:{port}",
                "target.start.timeout_s=30",
                "services.collector.mode=off",
                "services.microcks.flush_delay_s=0",
                "endpoints.spec_only=true",
                f"report.dir={self.reports}",
                *extra,
            ],
        )

    def play(self, cut: str, **options):
        out, err = io.StringIO(), io.StringIO()
        options.setdefault("interactive", False)
        code = play(cut, options.pop("settings", None) or self.settings(), hooks=self.hooks, run_root=self.reports,
                    stdout=out, stderr=err, preflight=False, **options)
        return code, out.getvalue(), err.getvalue()

    def verdicts(self) -> list[int]:
        return [item.get("exit_code") for item in index_runs(self.reports)]

    def test_conf_cut_fails_then_passes(self) -> None:
        code, out, err = self.play("conf")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.verdicts(), [3, 0], err)
        for cue in ("0–5 min · Le problème", "5–12 min · Enregistrer", "19–29 min · Rejouer et analyser",
                    "36–38 min · Bloquer en CI", "38–40 min · La version corrigée passe le contrôle",
                    "40–45 min · Limites, perspectives et questions", "Fin de la démo."):
            self.assertIn(cue, out)
        self.assertLess(out.index("Enregistrer"), out.index("Mocker et modéliser"))
        self.assertIn("Verdict: failed (exit 3)", out)
        self.assertIn("Verdict: passed (exit 0)", out)
        fixed = json.loads((self.reports / "runs" / index_runs(self.reports)[1]["id"] / "journeys-report.json").read_text())
        kinds = {signal["kind"] for signal in fixed["journeys"][0]["signals"]}
        self.assertNotIn("polling", kinds)
        self.assertNotIn("n_plus_one", kinds)
        self.assertEqual(fixed["journeys"][0]["budget"]["status"], "passed")

    def test_tia_cut_pauses_is_interrupted_and_resumes_from_a_stage(self) -> None:
        settings = self.settings()
        prompt = Prompt(interrupt_at=3)  # pauses: the opening slide, "Enregistrer", then Ctrl+C after "Mocker et modéliser"
        code, out, err = self.play("tia", settings=settings, interactive=True, prompt=prompt)
        self.assertEqual(code, 130, err)
        self.assertIn("3–8 min · Enregistrer", out)
        self.assertIn("8–12 min · Mocker et modéliser", out)
        self.assertNotIn("Rejouer et analyser", out)
        interrupted = index_runs(self.reports)[-1]["id"]
        manifest = json.loads((self.reports / "runs" / interrupted / "run.json").read_text())
        self.assertEqual(manifest["exit_code"], 130)
        self.assertEqual(manifest["stages"]["model"]["status"], "ok")
        self.assertNotIn("replay", manifest["stages"])

        prompt = Prompt()
        code, out, err = self.play("tia", settings=settings, interactive=True, prompt=prompt, from_stage="replay")
        self.assertEqual(code, 0, err)
        self.assertIn(f"Reprise de {interrupted} (depart) à l'étape replay", out)
        self.assertNotIn("Enregistrer", out.split("▶", 1)[1].split("▶", 1)[0])
        self.assertIn("12–19 min · Rejouer et analyser", out)
        self.assertNotIn("Contexte", out)  # no opening slide when resuming
        resumed = json.loads((self.reports / "runs" / interrupted / "run.json").read_text())
        self.assertEqual(resumed["exit_code"], 3)
        self.assertEqual({name: stage["status"] for name, stage in resumed["stages"].items()},
                         {name: "ok" for name in STAGE_ORDER})
        self.assertEqual(self.verdicts(), [3, 0])  # the resumed run kept its folder; then the fixed run
        # Pauses: after replay+analyze, after simulate, then between the two runs.
        self.assertEqual(prompt.calls, 3)

    def test_lab_cut_pauses_at_each_checkpoint(self) -> None:
        prompt = Prompt()
        code, out, err = self.play("lab", interactive=True, prompt=prompt, lab_duration="3h")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.verdicts(), [3, 0, 0], err)
        for step in range(1, 7):
            self.assertIn(f"(greenapi lab check {step})", out)
        self.assertIn("(greenapi doctor --lab)", out)
        self.assertIn("65–75 min · Pause", out)
        # Opening, end of step 1, step 2 (reading), the break, end of step 4, then between runs (twice).
        self.assertEqual(prompt.calls, 7)
        events = json.loads((self.reports / "runs" / index_runs(self.reports)[2]["id"] / "journeys-report.json").read_text())
        self.assertNotIn("polling", {signal["kind"] for signal in events["journeys"][0]["signals"]})
        corrected = json.loads((self.reports / "runs" / index_runs(self.reports)[1]["id"] / "journeys-report.json").read_text())
        self.assertIn("polling", {signal["kind"] for signal in corrected["journeys"][0]["signals"]})
        # The Lab checkpoints read the same history (P13-T01).
        context = LabContext(reports_root=self.reports, search=[self.root / "nowhere"])
        for step in (1, 3, 4, 6):
            result = lab_check(step, context)
            self.assertEqual(result.status, "pass", f"step {step}: {result.message}")
        self.assertEqual(lab_check(2, context).status, "fail")  # the participant writes signals.md
        self.assertEqual(lab_check(5, context).status, "fail")  # the pair is two ci-profile runs

    def test_from_needs_an_earlier_run(self) -> None:
        with self.assertRaises(InputError):
            self.play("conf", from_stage="replay")

    def test_fallback_runs_are_made_installed_labelled_and_never_pruned(self) -> None:
        settings = self.settings()
        out = io.StringIO()
        target = make_fallback("tia", settings, hooks=self.hooks, stdout=out, stderr=io.StringIO(), preflight=False,
                               now=datetime(2027, 3, 1, 9, 0, tzinfo=timezone.utc))
        self.assertEqual(target, self.demo / "fallback" / "tia")
        manifest = json.loads((target / "fallback.json").read_text())
        self.assertEqual(manifest["schema"], "greenapi.fallback/v1")
        self.assertEqual([(run["label"], run["exit_code"]) for run in manifest["runs"]], [("depart", 3), ("corrige", 0)])
        self.assertEqual(manifest["target"], "twin")
        files = sorted(str(path.relative_to(target)) for path in target.rglob("*") if path.is_file())
        self.assertFalse([name for name in files if name.endswith((".har", ".log")) or "/recordings/" in name or "/traces/" in name], files)
        self.assertIn("depart/dashboard.html", files)

        history = self.root / "history"
        installed = install_fallback("tia", self.demo, history, lang="fr", now=datetime(2027, 4, 8, 14, 0, tzinfo=timezone.utc))
        self.assertEqual([folder.name for folder in installed], ["20270408-140000-fallback", "20270408-140001-fallback"])
        for folder in installed:
            run_manifest = json.loads((folder / "run.json").read_text())
            report = json.loads((folder / "journeys-report.json").read_text())
            self.assertTrue(run_manifest["fallback"])
            self.assertEqual(run_manifest["run"]["id"], folder.name)
            self.assertTrue(report["run"]["fallback"])
            self.assertIn("Rapport pré-généré", (folder / "dashboard.html").read_text(encoding="utf-8"))
            self.assertIn("Rapport pré-généré", (folder / "summary.md").read_text(encoding="utf-8"))
        entries = index_runs(history)
        self.assertEqual([(entry["fallback"], entry["exit_code"]) for entry in entries], [(True, 3), (True, 0)])
        latest = json.loads((history / "latest.json").read_text())
        self.assertEqual(latest["run_id"], "20270408-140001-fallback")
        # A second install does not overwrite the first one.
        again = install_fallback("tia", self.demo, history, now=datetime(2027, 4, 8, 14, 0, tzinfo=timezone.utc))
        self.assertEqual([folder.name for folder in again], ["20270408-140002-fallback", "20270408-140003-fallback"])
        self.assertEqual(prune_runs(history, 1), [])
        self.assertEqual(len(index_runs(history)), 4)
        # An imported offline bundle restores the fallback folder under the cache's files.
        shutil.copytree(self.demo / "fallback", self.root / "cache-files" / "fallback")
        elsewhere = self.root / "elsewhere"
        installed = install_fallback("tia", self.root / "nothing-here", elsewhere, extra_roots=[self.root / "cache-files"])
        self.assertEqual(len(installed), 2)
        with self.assertRaises(InputError):
            install_fallback("conf", self.root / "nothing-here", elsewhere)


class DemoCommandTests(unittest.TestCase):
    def run_cli(self, *arguments: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
        environment = {**os.environ, "PYTHONPATH": str(ROOT)}
        return subprocess.run([sys.executable, "-m", "greenapi", *arguments], capture_output=True, text=True,
                              cwd=cwd or ROOT, env=environment, timeout=60)

    def test_cue_sheet_option(self) -> None:
        result = self.run_cli("demo", "--cut", "lab", "--cue-sheet")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, cue_sheet("lab"))

    def test_fallback_without_pre_generated_runs_says_how_to_make_them(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            demo = Path(scratch) / "journey-demo"
            shutil.copytree(DEMO, demo, ignore=shutil.ignore_patterns("target", "fallback", "__pycache__", "orchestrator"))
            environment_root = Path(scratch) / "cache"
            result = subprocess.run(
                [sys.executable, "-m", "greenapi", "--config", str(demo / "greenapi.yaml"), "--run-dir", str(Path(scratch) / "reports"),
                 "--non-interactive", "demo", "--cut", "conf", "--fallback"],
                capture_output=True, text=True, cwd=scratch, timeout=60,
                env={**os.environ, "PYTHONPATH": str(ROOT), "GREENAPI_CACHE_DIR": str(environment_root)},
            )
        self.assertEqual(result.returncode, 5, result.stderr)
        self.assertIn("--make-fallback", result.stderr)

    def test_unknown_cut_is_invalid_input(self) -> None:
        result = self.run_cli("demo", "--cut", "keynote")
        self.assertEqual(result.returncode, 5)


if __name__ == "__main__":
    unittest.main()
