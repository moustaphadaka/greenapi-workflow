"""Run history server and comparison (P09-T03, P07-T04 output)."""

from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from greenapi.cli import main
from greenapi.run_store import prune_runs
from greenapi.serve import HistoryServer, read_index, render_compare_page, render_index_page, resolve_inside, PathRefused, warning_for

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "dashboard" / "run"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def make_run(root: Path, run_id: str, *, calls_delta: int = 0, fallback: bool = False, exit_code: int = 3) -> None:
    target = root / "runs" / run_id
    shutil.copytree(FIXTURE, target)
    report = json.loads((target / "journeys-report.json").read_text(encoding="utf-8"))
    report["run"]["id"] = run_id
    report["run"]["fallback"] = fallback
    journey = report["journeys"][0]
    journey["metrics"]["internal_calls"] += calls_delta
    if calls_delta < 0:
        journey["signals"] = [s for s in journey["signals"] if s["kind"] != "n_plus_one"]
    (target / "journeys-report.json").write_text(json.dumps(report), encoding="utf-8")
    manifest = json.loads((target / "run.json").read_text(encoding="utf-8"))
    manifest["run"]["id"] = run_id
    manifest["fallback"] = fallback
    (target / "run.json").write_text(json.dumps(manifest), encoding="utf-8")
    (target / "dashboard.html").write_text(f"<!DOCTYPE html><title>{run_id}</title>", encoding="utf-8")
    index = read_index(root)
    index["runs"].append({
        "id": run_id, "profile": "demo", "timestamp": "2026-12-18T09:00:00.000Z",
        "status": "passed" if exit_code == 0 else "failed", "exit_code": exit_code, "fallback": fallback, "partial": False,
        "journeys": [{"id": "getQuote", "status": "completed", "budget": "passed" if exit_code == 0 else "failed"}],
    })
    (root / "index.json").write_text(json.dumps(index), encoding="utf-8")


class HistoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name) / "reports" / "greenapi"
        self.root.mkdir(parents=True)
        make_run(self.root, "20261218-090000-demo", fallback=True)
        make_run(self.root, "20261218-100000-demo", calls_delta=-3, exit_code=0)
        (Path(self.temporary.name) / "secret.txt").write_text("TOP-SECRET-CONTENT", encoding="utf-8")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def get(self, server: HistoryServer, path: str) -> tuple[int, str, dict]:
        try:
            with OPENER.open(server.url.rstrip("/") + path, timeout=5) as response:
                return response.status, response.read().decode("utf-8"), dict(response.headers)
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode("utf-8"), dict(error.headers)

    def test_listing_page(self) -> None:
        page = render_index_page(self.root, "en")
        for run_id in ("20261218-090000-demo", "20261218-100000-demo"):
            self.assertIn(run_id, page)
            self.assertIn(f'href="runs/{run_id}/dashboard.html"', page)
        self.assertIn("pre-generated", page)
        self.assertIn('data-runs="20261218-090000-demo:3,20261218-100000-demo:0"', page)
        self.assertIn('fetch("index.json"', page)
        listing = page[page.index("<main"):]
        self.assertLess(listing.index("20261218-100000-demo"), listing.index("20261218-090000-demo"))
        self.assertIn('<select id="run-a" name="a">', page)

    def test_comparison_page_and_json(self) -> None:
        code, page = render_compare_page(self.root, "20261218-090000-demo", "20261218-100000-demo", "en")
        self.assertEqual(code, 200)
        self.assertIn("Simulation against measurement", page)
        self.assertIn("simulated on mocks", page)
        self.assertIn("Signals that disappeared", page)
        self.assertIn("n_plus_one", page)
        code, _page = render_compare_page(self.root, "20261218-090000-demo", "nope", "en")
        self.assertEqual(code, 404)

    def test_http_server_lists_compares_and_refreshes(self) -> None:
        server = HistoryServer(self.root, port=0, poll_ms=100).start()
        try:
            self.assertEqual(server.bind, "127.0.0.1")
            status, body, headers = self.get(server, "/")
            self.assertEqual(status, 200)
            self.assertIn("20261218-100000-demo", body)
            self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
            status, body, _ = self.get(server, "/index.json")
            self.assertEqual([item["id"] for item in json.loads(body)["runs"]], ["20261218-090000-demo", "20261218-100000-demo"])
            status, body, _ = self.get(server, "/compare?a=20261218-090000-demo&b=20261218-100000-demo&format=json")
            comparison = json.loads(body)
            self.assertEqual(comparison["schema"], "greenapi.comparison/v1")
            self.assertEqual(comparison["journeys"][0]["metrics"]["internal_calls"]["delta"], -3)
            self.assertIn("calls", comparison["journeys"][0]["simulation_gap"])
            status, body, _ = self.get(server, "/compare?a=20261218-090000-demo&b=20261218-100000-demo&lang=fr")
            self.assertEqual(status, 200)
            self.assertIn("Simulation comparée à la mesure", body)
            status, body, _ = self.get(server, "/runs/20261218-100000-demo/")
            self.assertEqual((status, body), (200, "<!DOCTYPE html><title>20261218-100000-demo</title>"))
            # a new run lands: no restart needed
            make_run(self.root, "20261218-110000-demo", exit_code=0)
            status, body, _ = self.get(server, "/")
            self.assertIn("20261218-110000-demo", body)
        finally:
            server.stop()

    def test_refuses_paths_outside_the_reports_folder_and_writes(self) -> None:
        outside = Path(self.temporary.name) / "secret.txt"
        link = self.root / "runs" / "20261218-100000-demo" / "escape.txt"
        try:
            os.symlink(outside, link)
        except (OSError, NotImplementedError):
            link = None
        server = HistoryServer(self.root, port=0).start()
        try:
            for path in (
                "/runs/../../secret.txt",
                "/runs/%2e%2e/%2e%2e/secret.txt",
                "/runs/20261218-100000-demo/../../../secret.txt",
                "/runs/20261218-100000-demo/.hidden",
            ):
                status, body, _ = self.get(server, path)
                self.assertIn(status, (403, 404), path)
                self.assertNotIn("TOP-SECRET-CONTENT", body)
            if link is not None:
                status, body, _ = self.get(server, "/runs/20261218-100000-demo/escape.txt")
                self.assertEqual(status, 403)
            status, _body, _ = self.get(server, "/etc/passwd")
            self.assertEqual(status, 404)
            request = urllib.request.Request(server.url + "index.json", data=b"{}", method="POST")
            with self.assertRaises(urllib.error.HTTPError) as caught:
                OPENER.open(request, timeout=5)
            self.assertEqual(caught.exception.code, 405)
        finally:
            server.stop()
        with self.assertRaises(PathRefused):
            resolve_inside(self.root, "runs/../../secret.txt")

    def test_bind_warning_only_off_loopback(self) -> None:
        self.assertIsNone(warning_for("127.0.0.1"))
        self.assertIsNone(warning_for("::1"))
        self.assertIn("NFR-008", warning_for("0.0.0.0"))

    def test_pruning_keeps_fallback_runs(self) -> None:
        make_run(self.root, "20261218-110000-demo", exit_code=0)
        removed = prune_runs(self.root, 1, current="20261218-110000-demo")
        self.assertEqual(removed, ["20261218-100000-demo"])
        self.assertTrue((self.root / "runs" / "20261218-090000-demo").is_dir())
        self.assertEqual([item["id"] for item in read_index(self.root)["runs"]], ["20261218-090000-demo", "20261218-110000-demo"])


class ReportCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.root = self.base / "reports" / "greenapi"
        self.root.mkdir(parents=True)
        make_run(self.root, "20261218-090000-demo")
        make_run(self.root, "20261218-100000-demo", calls_delta=-3, exit_code=0)
        (self.root / "latest.json").write_text(json.dumps({"run_id": "20261218-100000-demo", "path": "runs/20261218-100000-demo"}))
        self.cwd = os.getcwd()
        os.chdir(self.base)

    def tearDown(self) -> None:
        os.chdir(self.cwd)
        self.temporary.cleanup()

    def cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_report_renders_again_from_stored_json(self) -> None:
        code, out, _err = self.cli("--lang", "en", "report", str(self.root / "runs" / "20261218-090000-demo"))
        self.assertEqual(code, 0)
        dashboard = self.root / "runs" / "20261218-090000-demo" / "dashboard.html"
        self.assertIn(str(dashboard), out)
        self.assertIn('<html lang="en"', dashboard.read_text(encoding="utf-8"))
        code, out, _err = self.cli("report")
        self.assertEqual(code, 0)
        self.assertIn("20261218-100000-demo", out)
        code, _out, err = self.cli("report", str(self.base / "missing"))
        self.assertEqual(code, 5)
        self.assertIn("is not a run folder", err)

    def test_compare_text_and_json(self) -> None:
        code, out, _err = self.cli("compare", "20261218-090000-demo", "20261218-100000-demo")
        self.assertEqual(code, 0)
        self.assertIn("internal_calls: 7 -> 4", out)
        self.assertIn("signal disappeared: n_plus_one", out)
        code, out, _err = self.cli("--json", "compare", str(self.root / "runs" / "20261218-090000-demo"), str(self.root / "runs" / "20261218-100000-demo" / "journeys-report.json"))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["schema"], "greenapi.comparison/v1")
        code, _out, err = self.cli("compare", "nope", "20261218-100000-demo")
        self.assertEqual(code, 5)
        self.assertIn("No journeys report", err)


if __name__ == "__main__":
    unittest.main()
