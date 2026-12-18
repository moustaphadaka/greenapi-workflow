"""Orchestration pieces of P10-T01 and the traffic sources of P04-T06.

Traffic sources (command, manual, HAR import), the run lock, stage
timeouts and the normalisation of ``mode`` values read by YAML 1.1.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from greenapi.config import load_config, normalise_modes
from greenapi.errors import EnvironmentProblem, InputError
from greenapi.lock import RunLock, lock_path
from greenapi.pipeline import StageTimeout, StageTimer
from greenapi.runtime import Hooks, Runtime
from greenapi.sources import CommandSource, HarSource, ManualSource, choose_source

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "samples" / "journey-demo"


def stub_runtime(root: Path, *, interactive: bool = True, record: dict | None = None, read_line=None) -> SimpleNamespace:
    lines: list[str] = []
    return SimpleNamespace(
        config={"record": {"timeout_s": 5, **(record or {})}, "target": {"url": "http://127.0.0.1:8095"}},
        interactive=interactive,
        environment={"PATH": os.environ.get("PATH", "")},
        run_dir=root,
        run_id="20270301-090000-local",
        base_dir=root,
        hooks=Hooks(read_line=read_line),
        out=lines.append,
        lines=lines,
        ingress_url=lambda: "http://127.0.0.1:18600",
    )


class SourceChoiceTests(unittest.TestCase):
    def test_auto_prefers_arazzo_then_command_then_manual(self) -> None:
        config = {"record": {"source": "auto", "command": None}}
        self.assertEqual(choose_source(config, {"id": "j", "arazzo": "j.arazzo.yaml"}), "arazzo")
        self.assertEqual(choose_source({"record": {"source": "auto", "command": "npm test"}}, {"id": "j"}), "command")
        self.assertEqual(choose_source(config, {"id": "j"}), "manual")
        self.assertEqual(choose_source({"record": {"source": "har", "command": "npm test"}}, {"id": "j", "arazzo": "x"}), "har")


class CommandSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_source(self, command: str | None, **record):
        runtime = stub_runtime(self.root, record={"command": command, **record})
        return CommandSource().run({"runtime": runtime, "journey": {"id": "getQuote", "inputs": str(self.root / "in.yaml")}})

    def test_the_command_sees_the_ingress_route_and_the_journey(self) -> None:
        script = self.root / "play.py"
        script.write_text(
            "import json, os\n"
            "keys = ('GREENAPI_BASE_URL', 'GREENAPI_JOURNEY', 'GREENAPI_RUN_ID', 'GREENAPI_INPUTS')\n"
            "json.dump({key: os.environ.get(key) for key in keys}, open('seen.json', 'w'))\n"
            "print('played')\n",
            encoding="utf-8",
        )
        result = self.run_source(f'"{sys.executable}" play.py')
        self.assertFalse(result.failed, result.message)
        seen = json.loads((self.root / "seen.json").read_text())
        self.assertEqual(seen["GREENAPI_BASE_URL"], "http://127.0.0.1:18600")
        self.assertEqual(seen["GREENAPI_JOURNEY"], "getQuote")
        self.assertEqual(seen["GREENAPI_RUN_ID"], "20270301-090000-local")
        self.assertTrue(seen["GREENAPI_INPUTS"].endswith("in.yaml"))
        self.assertIn("played", (self.root / "logs" / "record-getQuote.log").read_text())

    def test_failures_are_reported_with_the_log(self) -> None:
        result = self.run_source(f'"{sys.executable}" -c "import sys; sys.exit(3)"')
        self.assertTrue(result.failed)
        self.assertIn("exited with code 3", result.message)
        with self.assertRaises(InputError) as caught:
            self.run_source(None)
        self.assertEqual(caught.exception.exit_code, 5)
        with self.assertRaises(EnvironmentProblem) as caught:
            self.run_source(f'"{sys.executable}" -c "import time; time.sleep(5)"', timeout_s=0.5)
        self.assertEqual(caught.exception.exit_code, 6)
        self.assertIn("record.timeout_s", caught.exception.fix)


class ManualSourceTests(unittest.TestCase):
    def test_non_interactive_runs_refuse_a_manual_recording_with_exit_5(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            runtime = stub_runtime(Path(scratch), interactive=False)
            with self.assertRaises(InputError) as caught:
                ManualSource().run({"runtime": runtime, "journey": {"id": "getQuote"}})
        self.assertEqual(caught.exception.exit_code, 5)
        self.assertIn("record.source", caught.exception.fix)

    def test_enter_or_the_timeout_ends_the_recording(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            runtime = stub_runtime(Path(scratch), read_line=lambda prompt: "")
            result = ManualSource().run({"runtime": runtime, "journey": {"id": "getQuote"}})
            self.assertIn("ended with Enter", result.message)
            self.assertIn("http://127.0.0.1:18600", runtime.lines[0])
            blocked = threading.Event()
            runtime = stub_runtime(Path(scratch), record={"timeout_s": 0.2}, read_line=lambda prompt: blocked.wait(5) and "")
            started = time.monotonic()
            result = ManualSource().run({"runtime": runtime, "journey": {"id": "getQuote"}})
            blocked.set()
        self.assertIn("after the 0.2 s timeout", result.message)
        self.assertLess(time.monotonic() - started, 3)


def har_entry(url: str, body: str, content_type: str = "application/json", method: str = "GET") -> dict:
    return {
        "startedDateTime": "2027-03-01T09:00:00.000Z",
        "time": 12,
        "request": {"method": method, "url": url, "httpVersion": "HTTP/1.1", "headers": [], "queryString": [],
                    "cookies": [], "headersSize": -1, "bodySize": 0},
        "response": {"status": 200, "statusText": "OK", "httpVersion": "HTTP/1.1",
                     "headers": [{"name": "Content-Type", "value": content_type}], "cookies": [],
                     "content": {"size": len(body), "mimeType": content_type, "text": body},
                     "redirectURL": "", "headersSize": -1, "bodySize": len(body)},
        "cache": {},
        "timings": {"send": 1, "wait": 10, "receive": 1},
    }


class HarSourceTests(unittest.TestCase):
    def test_import_keeps_api_calls_and_never_the_captured_values(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            har = root / "browser.har"
            har.write_text(json.dumps({"log": {"version": "1.2", "creator": {"name": "test", "version": "1"}, "entries": [
                har_entry("http://127.0.0.1:8095/devis/D-7781/statut", json.dumps({"devisId": "D-7781", "statut": "EN_ATTENTE_SIGNATURE"})),
                har_entry("http://127.0.0.1:8095/app.css", "body{}", "text/css"),
                har_entry("https://cdn.example.com/lib.js", "x()", "application/javascript"),
                har_entry("https://gateway.example.org/devis/D-7781/synthese", json.dumps({"devisId": "D-7781", "primeTotale": 912.37})),
            ]}}), encoding="utf-8")
            config = load_config(DEMO / "greenapi.yaml", profile="demo", environment={},
                                 set_values=["record.source=har", f"record.har={har}"]).values
            run_dir = root / "runs" / "20270301-090000-demo"
            (run_dir / "recordings").mkdir(parents=True)
            runtime = Runtime(config, run_dir, base_dir=DEMO, interactive=False, out=lambda line: None)
            recording = run_dir / "recordings" / "getQuote.record.har"
            result = HarSource().run({"runtime": runtime, "journey": config["journeys"][0], "recording": recording})
            self.assertFalse(result.live)
            self.assertEqual(result.imported, 2)
            self.assertIn("skipped 2 other request(s)", result.message)
            text = recording.read_text(encoding="utf-8")
        for value in ("D-7781", "EN_ATTENTE_SIGNATURE", "912.37"):
            self.assertNotIn(value, text, "NFR-006: captured values never reach a file")
        self.assertIn("/devis/{devisId}/statut", text)
        self.assertIn("the per-run key is never written", text)
        with self.assertRaises(InputError):
            HarSource().run({"runtime": SimpleNamespace(config={"record": {"har": None}}), "journey": {"id": "j"}, "recording": "x"})


class RunLockTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.path = Path(self.temporary.name) / "locks" / "run.lock"

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_one_run_at_a_time_per_port_map(self) -> None:
        config = {"target": {"url": "http://127.0.0.1:8095"}, "services": {"ports": {"ingress": 18600}}, "safety": {"bind": "127.0.0.1"}}
        other = {**config, "target": {"url": "http://127.0.0.1:8096"}}
        root = Path(self.temporary.name)
        self.assertEqual(lock_path(config, root), lock_path(json.loads(json.dumps(config)), root))
        self.assertNotEqual(lock_path(config, root), lock_path(other, root))

    def test_a_live_holder_is_refused_and_a_dead_one_reclaimed(self) -> None:
        holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            self.path.parent.mkdir(parents=True)
            self.path.write_text(json.dumps({"pid": holder.pid, "started_at": "2027-03-01T09:00:00+00:00", "run": "earlier"}))
            with self.assertRaises(EnvironmentProblem) as caught:
                RunLock(self.path, run_id="now").acquire()
            self.assertEqual(caught.exception.exit_code, 6)
            self.assertIn(f"pid {holder.pid}", str(caught.exception))
        finally:
            holder.kill()
            holder.wait()
        lock = RunLock(self.path, run_id="now")
        notice = lock.acquire()
        self.assertIn("Reclaimed the lock", notice)
        self.assertEqual(lock.holder()["run"], "now")
        lock.release()
        self.assertFalse(self.path.exists())

    def test_context_manager_and_release_only_its_own_lock(self) -> None:
        with RunLock(self.path, run_id="first") as lock:
            self.assertTrue(lock.held)
            self.assertIsNone(RunLock(self.path.with_name("other.lock"), run_id="x").acquire())
        self.assertFalse(self.path.exists())
        lock = RunLock(self.path, run_id="mine")
        lock.acquire()
        self.path.write_text(json.dumps({"pid": 1, "run": "someone else"}))
        lock.release()
        self.assertTrue(self.path.exists(), "a lock rewritten by another process is left alone")


class StageTimerTests(unittest.TestCase):
    def test_a_stage_past_its_timeout_fails_with_exit_6(self) -> None:
        with self.assertRaises(StageTimeout) as caught:
            with StageTimer("record", 0.1):
                for _ in range(300):
                    time.sleep(0.01)
        self.assertEqual(caught.exception.exit_code, 6)
        self.assertIn("services.stage_timeout_s", caught.exception.fix)

    def test_no_timeout_and_quick_stages(self) -> None:
        with StageTimer("model", None) as timer:
            time.sleep(0.01)
        self.assertFalse(timer.fired)
        with StageTimer("model", 5) as timer:
            pass
        self.assertFalse(timer.fired)
        with self.assertRaises(KeyboardInterrupt):  # a real Ctrl+C is not a timeout
            with StageTimer("model", 5):
                raise KeyboardInterrupt


class ModeTests(unittest.TestCase):
    def test_yaml_booleans_become_mode_words(self) -> None:
        value = {"services": {"collector": {"mode": False}, "microcks": {"mode": True}},
                 "dependencies": [{"name": "a", "mode": False}], "target": {"java_agent": False}}
        normalised = normalise_modes(value)
        self.assertEqual(normalised["services"]["collector"]["mode"], "off")
        self.assertEqual(normalised["services"]["microcks"]["mode"], "on")
        self.assertEqual(normalised["dependencies"][0]["mode"], "off")
        self.assertIs(normalised["target"]["java_agent"], False)

    def test_off_in_a_file_is_a_mode(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "greenapi.yaml"
            path.write_text("version: 1\nproject: {name: demo}\nservices:\n  collector:\n    mode: off\n", encoding="utf-8")
            config = load_config(path, environment={})
            self.assertEqual(config.values["services"]["collector"]["mode"], "off")
            config = load_config(path, environment={"GREENAPI_SERVICES__MICROCKS__MODE": "off"})
            self.assertEqual(config.values["services"]["microcks"]["mode"], "off")

    def test_profile_defaults_show_their_origin(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "greenapi.yaml"
            path.write_text("version: 1\nproject: {name: demo}\n", encoding="utf-8")
            config = load_config(path, profile="ci", environment={})
        self.assertIs(config.values["ci"]["strict"], True)
        self.assertIs(config.values["safety"]["allow_writes"], False)
        self.assertIn("ci", config.origins["ci.strict"])


if __name__ == "__main__":
    unittest.main()
