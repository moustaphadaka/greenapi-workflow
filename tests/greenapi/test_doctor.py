"""``greenapi doctor`` and the preflight on simulated environments (P10-T02).

Every probe of the machine goes through a seam of :class:`DoctorContext`
(``which``, ``runner``, ``port_busy``, ``disk_free``, ``host_memory``, the
container runtime, the artefact cache), so each check is exercised without
touching the real machine.
"""

from __future__ import annotations

import hashlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from greenapi import doctor
from greenapi.doctor import CheckResult, DoctorContext, overall, preflight, render
from greenapi.errors import EnvironmentProblem, InputError
from greenapi.observers.containers import ArtefactCache, load_versions

GIB = 1024**3


class FakeRuntime:
    def __init__(self, name: str = "podman", memory: int | None = 8 * GIB, images: set[str] | None = None) -> None:
        self.name = name
        self.memory = memory
        self.images = images or set()

    def call(self, *arguments, **options):
        return SimpleNamespace(stdout=str(self.memory) if self.memory is not None else "", returncode=0)

    def image_present(self, reference: str) -> bool:
        return reference in self.images


def config(**overrides) -> dict:
    values = {
        "profile": "local",
        "target": {"url": "http://127.0.0.1:8095", "java_agent": True, "start": {"command": "java -jar app.jar"}},
        "dependencies": [{"name": "pricing", "mode": "mock"}],
        "journeys": [],
        "record": {},
        "services": {"microcks": {"mode": "auto"}, "collector": {"mode": "auto"}, "ports": {"ingress": 18600}},
        "safety": {"allow_hosts": ["127.0.0.1", "localhost"]},
        "report": {"dir": "."},
    }
    for key, value in overrides.items():
        values[key] = value
    return values


class DoctorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.cache = ArtefactCache(self.root / "cache", load_versions())

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def context(self, values: dict | None = None, **seams) -> DoctorContext:
        seams.setdefault("which", lambda name: None)
        seams.setdefault("runtime", None)
        seams.setdefault("port_busy", lambda port: False)
        seams.setdefault("disk_free", lambda path: 50 * GIB)
        seams.setdefault("host_memory", lambda: 16 * GIB)
        seams.setdefault("cache", self.cache)
        return DoctorContext(config=values or config(), **seams)

    def test_container_runtime_per_platform(self) -> None:
        for system, hint in (("Windows", "Podman Desktop"), ("Darwin", "podman machine init"), ("Linux", "package manager")):
            result = doctor.check_container_runtime(self.context(system=system))
            self.assertEqual(result.status, "fail")
            self.assertIn(hint, result.fix)
        not_needed = config(services={"microcks": {"mode": "url"}, "collector": {"mode": "off"}, "ports": {}})
        self.assertEqual(doctor.check_container_runtime(self.context(not_needed)).status, "warn")
        self.assertEqual(doctor.check_container_runtime(self.context(runtime=FakeRuntime())).status, "pass")

    def test_memory(self) -> None:
        self.assertEqual(doctor.check_host_memory(self.context(host_memory=lambda: 4 * GIB)).status, "warn")
        self.assertEqual(doctor.check_host_memory(self.context(host_memory=lambda: None)).status, "warn")
        self.assertEqual(doctor.check_host_memory(self.context()).status, "pass")
        small = doctor.check_runtime_memory(self.context(runtime=FakeRuntime(memory=2 * GIB)))
        self.assertEqual(small.status, "warn")
        self.assertIn("NFR-011", small.message)
        self.assertEqual(doctor.check_runtime_memory(self.context(runtime=FakeRuntime(memory=None))).status, "warn")
        self.assertIsNone(doctor.check_runtime_memory(self.context()))

    def test_disk(self) -> None:
        self.assertEqual(doctor.check_disk(self.context(disk_free=lambda path: 100 * 1024**2)).status, "fail")
        self.assertEqual(doctor.check_disk(self.context(disk_free=lambda path: 1 * GIB)).status, "warn")
        self.assertEqual(doctor.check_disk(self.context()).status, "pass")

    def test_ports(self) -> None:
        result = doctor.check_ports(self.context(port_busy=lambda port: port == 18600))
        self.assertEqual(result.status, "fail")
        self.assertIn("ingress=18600", result.message)
        result = doctor.check_ports(self.context(port_busy=lambda port: port == 8095))
        self.assertIn("target=8095", result.message)
        self.assertEqual(doctor.check_ports(self.context()).status, "pass")
        self.assertIsNone(doctor.check_ports(self.context(stages=("model", "analyze"))))

    def test_images_online_and_offline(self) -> None:
        result = doctor.check_images(self.context(runtime=FakeRuntime()))
        self.assertEqual(result.status, "warn")
        self.assertIn("microcks, collector", result.message)
        offline = config(services={"microcks": {"mode": "auto"}, "collector": {"mode": "auto"}, "ports": {}, "offline": True})
        self.assertEqual(doctor.check_images(self.context(offline, runtime=FakeRuntime())).status, "fail")
        versions = load_versions()
        present = {doctor.image_reference(versions["images"][name]) for name in ("microcks", "collector")}
        self.assertEqual(doctor.check_images(self.context(runtime=FakeRuntime(images=present))).status, "pass")

    def test_java_agent_checksum(self) -> None:
        jar = b"agent bytes"
        versions = load_versions()
        versions["java_agent"] = {**versions["java_agent"], "sha256": hashlib.sha256(jar).hexdigest()}
        cache = ArtefactCache(self.root / "agent-cache", versions)
        result = doctor.check_agent(self.context(cache=cache, versions=versions))
        self.assertEqual(result.status, "warn")
        self.assertIn("is not cached", result.message)
        cache.agent_path.parent.mkdir(parents=True, exist_ok=True)
        cache.agent_path.write_bytes(b"tampered")
        offline = config(services={"microcks": {"mode": "auto"}, "collector": {"mode": "auto"}, "ports": {}, "offline": True})
        result = doctor.check_agent(self.context(offline, cache=cache, versions=versions))
        self.assertEqual(result.status, "fail")
        self.assertIn("wrong checksum", result.message)
        cache.agent_path.write_bytes(jar)
        self.assertEqual(doctor.check_agent(self.context(cache=cache, versions=versions)).status, "pass")
        no_agent = config(target={"url": "http://127.0.0.1:8095", "java_agent": False})
        self.assertIsNone(doctor.check_agent(self.context(no_agent)))

    def test_jdk_only_for_the_demo_and_the_lab(self) -> None:
        self.assertIsNone(doctor.check_jdk(self.context()))
        demo = config(profile="demo")
        self.assertEqual(doctor.check_jdk(self.context(demo)).status, "warn")

        def runner(command, **options):
            return subprocess.CompletedProcess(command, 0, stdout="", stderr=f"{command[0]} version 21\n")

        result = doctor.check_jdk(self.context(demo, which=lambda name: f"/usr/bin/{name}", runner=runner))
        self.assertEqual(result.status, "pass")
        self.assertIn("java version 21", result.message)
        self.assertEqual(doctor.check_jdk(self.context(lab=True)).status, "warn")

    def test_configuration_files_and_safety_are_input_errors(self) -> None:
        missing = config(dependencies=[{"name": "pricing", "mode": "mock", "contract": str(self.root / "absent.yaml")}])
        result = doctor.check_configuration_files(self.context(missing))
        self.assertEqual((result.status, result.exit_code), ("fail", 5))
        self.assertIn("dependencies[pricing].contract", result.message)
        outside = config(target={"url": "https://api.example.com", "java_agent": False})
        result = doctor.check_safety(self.context(outside))
        self.assertEqual((result.status, result.exit_code), ("fail", 5))
        self.assertIn("api.example.com", result.message)

    def test_overall_render_and_preflight(self) -> None:
        results = [CheckResult("a", "pass", "ok"), CheckResult("b", "warn", "meh", "do x")]
        self.assertEqual(overall(results), ("warn", 0))
        self.assertIn("fix: do x", render(results))
        self.assertEqual(overall([*results, CheckResult("c", "fail", "no")]), ("fail", 6))
        with self.assertRaises(EnvironmentProblem) as caught:
            preflight(self.context(port_busy=lambda port: True))
        self.assertIn("Preflight:", str(caught.exception))
        missing = config(dependencies=[{"name": "pricing", "mode": "mock", "contract": str(self.root / "absent.yaml")}])
        with self.assertRaises(InputError):
            preflight(self.context(missing, runtime=FakeRuntime()))

    def test_a_broken_check_does_not_hide_the_others(self) -> None:
        registry = doctor.CheckRegistry()
        registry.register("broken", lambda context: 1 / 0)
        registry.register("fine", lambda context: CheckResult("fine", "pass", "ok"))
        with self.assertRaises(ValueError):
            registry.register("fine", lambda context: None)
        results = registry.run(self.context())
        self.assertEqual([(result.name, result.status) for result in results], [("broken", "warn"), ("fine", "pass")])


if __name__ == "__main__":
    unittest.main()
