from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from greenapi.errors import EXIT_ENVIRONMENT, EnvironmentProblem
from greenapi.observers.containers import (
    ArtefactCache,
    ContainerRuntime,
    ContainerSpec,
    Mount,
    Port,
    ServiceManager,
    detect_runtime,
    image_reference,
    load_versions,
    require_runtime,
    user_cache_dir,
)

FAKE = Path(__file__).with_name("fake_runtime.py")


class FakeRunner:
    def __init__(self, replies=None):
        self.calls = []
        self.replies = replies or {}

    def __call__(self, args, **kwargs):
        self.calls.append(list(args))
        key = (Path(args[0]).name, args[1] if len(args) > 1 else "")
        code, out, err = self.replies.get(key, (0, "", ""))
        return subprocess.CompletedProcess(args, code, out, err)


class RuntimeDetectionTests(unittest.TestCase):
    def test_podman_first_then_docker(self) -> None:
        which = {"podman": "/usr/bin/podman", "docker": "/usr/bin/docker"}.get
        runner = FakeRunner({("podman", "info"): (125, "", "cannot connect")})
        runtime = detect_runtime("auto", which=which, runner=runner)
        self.assertEqual(runtime.name, "docker")
        self.assertEqual([call[:2] for call in runner.calls], [["/usr/bin/podman", "info"], ["/usr/bin/docker", "info"]])
        self.assertEqual(detect_runtime("auto", which=which, runner=FakeRunner()).name, "podman")

    def test_configured_runtime_only(self) -> None:
        which = {"podman": "/usr/bin/podman", "docker": "/usr/bin/docker"}.get
        self.assertEqual(detect_runtime("docker", which=which, runner=FakeRunner()).name, "docker")
        self.assertIsNone(detect_runtime("docker", which={"podman": "/usr/bin/podman"}.get, runner=FakeRunner()))

    def test_no_runtime_is_exit_6_with_fix(self) -> None:
        with self.assertRaises(EnvironmentProblem) as missing:
            require_runtime("auto", which=lambda name: None)
        self.assertEqual(missing.exception.exit_code, EXIT_ENVIRONMENT)
        self.assertIn("services.microcks.mode", missing.exception.describe())


class ServiceManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.log = self.root / "calls.jsonl"
        self.state = self.root / "state.json"
        self.env = {**os.environ, "FAKE_RUNTIME_LOG": str(self.log), "FAKE_RUNTIME_STATE": str(self.state)}

        def runner(args, **kwargs):
            return subprocess.run(args, env=self.env, **kwargs)

        self.runtime = ContainerRuntime("docker", [sys.executable, str(FAKE)], runner)

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_starts_labelled_loopback_containers_and_tears_down_in_reverse(self) -> None:
        manager = ServiceManager(self.runtime, "20261218-101500-demo", self.root / "logs", sleep=lambda s: None)
        probes = iter([False, True])
        traces = self.root / "traces"
        traces.mkdir()
        with manager:
            manager.start(ContainerSpec("collector", "otel/collector@sha256:1", [Port(14318, 4318)],
                                        mounts=[Mount(traces, "/data")], memory="256m"))
            manager.start(ContainerSpec("microcks", "quay.io/microcks@sha256:2", [Port(18585, 8080)],
                                        env={"A": "1"}, memory="1g", ready=lambda: next(probes)))
        run_calls = [call for call in self.calls() if call[0] == "run"]
        self.assertEqual(len(run_calls), 2)
        first = run_calls[0]
        self.assertIn("greenapi.run=20261218-101500-demo", first)
        self.assertIn("127.0.0.1:14318:4318", first)
        self.assertEqual(first[first.index("--memory") + 1], "256m")
        self.assertIn(f"type=bind,source={traces.resolve()},target=/data", first)
        self.assertEqual(first[first.index("--name") + 1], "greenapi-20261218-101500-demo-collector")
        removals = [call[2] for call in self.calls() if call[0] == "rm"]
        self.assertEqual(removals[-2:], ["greenapi-20261218-101500-demo-microcks", "greenapi-20261218-101500-demo-collector"])
        self.assertEqual((self.root / "logs" / "microcks.log").read_text().strip(),
                         "log of greenapi-20261218-101500-demo-microcks")

    def test_port_conflict_names_the_port_and_the_setting(self) -> None:
        self.state.write_text(json.dumps({"fail_run": "Bind for 127.0.0.1:18585 failed: port is already allocated"}))
        manager = ServiceManager(self.runtime, "r1", self.root / "logs")
        with self.assertRaises(EnvironmentProblem) as conflict:
            manager.start(ContainerSpec("microcks", "img", [Port(18585, 8080)]))
        self.assertIn("18585", conflict.exception.describe())
        self.assertIn("services.ports.microcks", conflict.exception.describe())

    def test_readiness_timeout_saves_logs(self) -> None:
        ticks = iter(range(0, 1000, 10))
        manager = ServiceManager(self.runtime, "r2", self.root / "logs", sleep=lambda s: None, clock=lambda: next(ticks))
        with self.assertRaises(EnvironmentProblem) as late:
            manager.start(ContainerSpec("microcks", "img", ready=lambda: False, ready_timeout_s=30))
        self.assertIn("not ready", str(late.exception))
        self.assertTrue((self.root / "logs" / "microcks.log").exists())
        manager.teardown()

    def test_orphans_of_dead_runs_are_removed(self) -> None:
        self.state.write_text(json.dumps({"ps": [
            ["id-old", "greenapi-old-microcks", "old", "999999999"],
            ["id-live", "greenapi-live-microcks", "live", str(os.getppid())],
            ["id-mine", "greenapi-r3-microcks", "r3", str(os.getpid())],
        ]}))
        removed = ServiceManager(self.runtime, "r3", self.root / "logs").remove_orphans()
        self.assertEqual(removed, ["greenapi-old-microcks"])


class ArtefactCacheTests(unittest.TestCase):
    def test_agent_download_checksum_and_reuse(self) -> None:
        payload = b"fake agent jar"
        versions = load_versions()
        versions["java_agent"] = {**versions["java_agent"], "sha256": hashlib.sha256(payload).hexdigest()}
        opened = []

        def opener(url, timeout):
            opened.append(url)
            return io.BytesIO(payload)

        with tempfile.TemporaryDirectory() as folder:
            cache = ArtefactCache(Path(folder), versions, opener=opener)
            jar = cache.agent_jar()
            self.assertEqual(jar.read_bytes(), payload)
            self.assertEqual(cache.agent_jar(), jar)
            self.assertEqual(len(opened), 1)
            jar.write_bytes(b"tampered")
            with self.assertRaises(EnvironmentProblem):
                cache.agent_jar(download=False)

    def test_checksum_mismatch_deletes_the_download(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            cache = ArtefactCache(Path(folder), opener=lambda url, timeout: io.BytesIO(b"not the pinned jar"))
            with self.assertRaises(EnvironmentProblem) as mismatch:
                cache.agent_jar()
            self.assertIn("NFR-014", str(mismatch.exception))
            self.assertEqual(list(Path(folder, "agents").iterdir()), [])

    def test_images_are_pulled_by_digest_once(self) -> None:
        runner = FakeRunner({("docker", "image"): (1, "", "missing")})
        runtime = ContainerRuntime("docker", ["docker"], runner)
        cache = ArtefactCache(Path("unused"))
        reference = cache.ensure_image(runtime, "microcks")
        self.assertEqual(reference, image_reference(load_versions()["images"]["microcks"]))
        self.assertIn("@sha256:", reference)
        self.assertEqual(runner.calls[-1], ["docker", "pull", reference])
        with self.assertRaises(EnvironmentProblem):
            cache.ensure_image(runtime, "microcks", pull=False)

    def test_cache_folder_override(self) -> None:
        previous = os.environ.get("GREENAPI_CACHE_DIR")
        os.environ["GREENAPI_CACHE_DIR"] = "/tmp/greenapi-cache-test"
        try:
            self.assertEqual(user_cache_dir(), Path("/tmp/greenapi-cache-test"))
        finally:
            if previous is None:
                os.environ.pop("GREENAPI_CACHE_DIR")
            else:
                os.environ["GREENAPI_CACHE_DIR"] = previous


@unittest.skipUnless(os.environ.get("GREENAPI_CONTAINER_TESTS") == "1", "set GREENAPI_CONTAINER_TESTS=1 with a runtime")
class ContainerIntegrationTests(unittest.TestCase):
    def test_collector_starts_and_stops(self) -> None:
        runtime = require_runtime()
        cache = ArtefactCache()
        image = cache.ensure_image(runtime, "collector")
        with tempfile.TemporaryDirectory() as folder:
            manager = ServiceManager(runtime, "it-collector", Path(folder) / "logs")
            with manager:
                manager.start(ContainerSpec("collector", image, memory=cache.memory_limit("collector")))
            self.assertFalse(any(row["run"] == "it-collector" for row in runtime.labelled()))


if __name__ == "__main__":
    unittest.main()
