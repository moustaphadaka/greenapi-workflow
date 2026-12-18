"""P10-T03: prefetch, offline bundle export and import, refusals."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from greenapi.cli import main
from greenapi.errors import EXIT_ENVIRONMENT, EXIT_INVALID_INPUT, EnvironmentProblem
from greenapi.observers.containers import ArtefactCache, ContainerRuntime, image_reference
from greenapi.prefetch import (
    BUNDLE_SCHEMA,
    BundleError,
    bundle_services,
    export_bundle,
    import_bundle,
    local_alias,
    prefetch,
    same_image_id,
)

AGENT_BYTES = b"fake OpenTelemetry Java agent"
MICROCKS_DIGEST = "sha256:" + "a" * 64
COLLECTOR_DIGEST = "sha256:" + "b" * 64


def versions(**overrides):
    data = {
        "images": {
            "microcks": {"image": "quay.io/microcks/microcks-uber", "tag": "1.16.0-native", "digest": MICROCKS_DIGEST, "bundle": True},
            "collector": {"image": "otel/opentelemetry-collector-contrib", "tag": "0.167.0", "digest": COLLECTOR_DIGEST, "bundle": True},
            "python_base": {"image": "python", "tag": "3.12-slim", "digest": "sha256:" + "c" * 64},
        },
        "java_agent": {
            "name": "opentelemetry-javaagent",
            "version": "0.0-test",
            "url": "https://agent.invalid/opentelemetry-javaagent.jar",
            "sha256": hashlib.sha256(AGENT_BYTES).hexdigest(),
        },
    }
    for key, value in overrides.items():
        data[key] = value
    return data


class FakeStore:
    """An in-process image store behind the docker command line."""

    def __init__(self, *, podman: bool = False, load_id: str | None = None) -> None:
        self.refs: dict[str, str] = {}
        self.calls: list[list[str]] = []
        self.podman = podman
        self.load_id = load_id

    def _id_for(self, reference: str) -> str | None:
        if reference in self.refs:
            return self.refs[reference]
        bare = reference.split(":", 1)[-1]
        for image_id in self.refs.values():
            if image_id.split(":", 1)[-1] == bare:
                return image_id
        return None

    def _show(self, image_id: str) -> str:
        return image_id.split(":", 1)[-1] if self.podman else image_id

    def __call__(self, args, **kwargs):
        args = list(args)
        self.calls.append(args[1:])
        verb = args[1]
        out, code = "", 0
        if verb == "info":
            pass
        elif verb == "image" and args[3] == "--format":
            image_id = self._id_for(args[5])
            out, code = (self._show(image_id) + "\n", 0) if image_id else ("", 1)
        elif verb == "image":
            code = 0 if self._id_for(args[3]) else 1
        elif verb == "pull":
            digest = args[2].rsplit("@", 1)[-1]
            self.refs[args[2]] = "sha256:" + hashlib.sha256(digest.encode()).hexdigest()
        elif verb == "save":
            image_id = self._id_for(args[4])
            Path(args[3]).write_text(json.dumps({"id": image_id, "layers": "x" * 2048}))
        elif verb == "load":
            image_id = self.load_id or json.loads(Path(args[3]).read_text())["id"]
            self.refs[image_id] = image_id
            out = f"Loaded image ID: {image_id}\n"
        elif verb == "tag":
            self.refs[args[3]] = self._id_for(args[2])
        else:
            code = 2
        return subprocess.CompletedProcess(args, code, out, "")

    def verbs(self) -> list[str]:
        return [call[0] for call in self.calls]


def opener_for(data: bytes):
    def opener(url, timeout=None):
        return contextlib.closing(io.BytesIO(data))

    return opener


class BundleTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def online(self):
        store = FakeStore()
        cache = ArtefactCache(self.root / "online-cache", versions(), opener=opener_for(AGENT_BYTES))
        return store, ContainerRuntime("docker", ["docker"], store), cache

    def offline(self, store=None, pins=None):
        store = store or FakeStore()

        def no_network(url, timeout=None):
            raise OSError("network disabled")

        cache = ArtefactCache(self.root / "offline-cache", pins or versions(), opener=no_network)
        return store, ContainerRuntime("docker", ["docker"], store), cache

    def exported(self, include=()):
        store, runtime, cache = self.online()
        result = prefetch(cache, runtime, wheels=False)
        wheels = cache.root / "wheels"
        wheels.mkdir(parents=True, exist_ok=True)
        (wheels / "PyYAML-6.0.2-cp312-none-any.whl").write_bytes(b"wheel bytes")
        bundle = self.root / "greenapi-offline.tar"
        manifest = export_bundle(cache, runtime, bundle, include=include)
        return result, manifest, bundle

    def test_bundle_services_follow_the_flag(self) -> None:
        self.assertEqual(bundle_services(versions()), ["microcks", "collector"])
        unflagged = versions()
        for pin in unflagged["images"].values():
            pin.pop("bundle", None)
        self.assertEqual(bundle_services(unflagged), ["microcks", "collector"])

    def test_prefetch_pulls_by_digest_and_records_image_ids(self) -> None:
        store, runtime, cache = self.online()
        result = prefetch(cache, runtime, wheels=False)
        pinned = image_reference(cache.versions["images"]["microcks"])
        self.assertEqual(result.images["microcks"], pinned)
        self.assertIn(["pull", pinned], store.calls)
        self.assertNotIn("python_base", result.images)
        state = cache.state()
        self.assertTrue(state["images"]["microcks"]["image_id"].startswith("sha256:"))
        self.assertEqual(state["images"]["collector"]["digest"], COLLECTOR_DIGEST)
        self.assertEqual(result.agent.read_bytes(), AGENT_BYTES)

    def test_prefetch_without_runtime_is_an_environment_problem(self) -> None:
        _, _, cache = self.online()
        with self.assertRaises(EnvironmentProblem) as missing:
            prefetch(cache, None, wheels=False)
        self.assertEqual(missing.exception.exit_code, EXIT_ENVIRONMENT)
        result = prefetch(cache, None, services=[], wheels=False)
        self.assertEqual(result.images, {})

    def test_wheel_download_problems_are_warnings(self) -> None:
        _, _, cache = self.online()

        def failing(command, **kwargs):
            return subprocess.CompletedProcess(command, 1, "", "ERROR: network unreachable")

        result = prefetch(cache, None, services=[], agent=False, runner=failing)
        self.assertEqual(result.wheels, [])
        self.assertIn("network unreachable", result.problems[0])

    def test_export_import_round_trip_on_a_machine_without_network(self) -> None:
        notes = self.root / "lab-notes.txt"
        notes.write_text("checkpoint list")
        folder = self.root / "fallback"
        (folder / "conf").mkdir(parents=True)
        (folder / "conf" / "journeys-report.json").write_text("{}")
        _, manifest, bundle = self.exported(include=[notes, folder])
        self.assertEqual(manifest["schema"], BUNDLE_SCHEMA)
        files = {entry["file"]: entry for entry in manifest["entries"]}
        self.assertEqual(set(files), {
            "images/microcks.tar", "images/collector.tar", "agents/opentelemetry-javaagent-0.0-test.jar",
            "wheels/PyYAML-6.0.2-cp312-none-any.whl", "files/lab-notes.txt", "files/fallback.tar",
        })
        for entry in files.values():
            self.assertRegex(entry["sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(files["images/microcks.tar"]["digest"], MICROCKS_DIGEST)

        store, runtime, cache = self.offline()
        outcome = import_bundle(cache, runtime, bundle)
        alias = local_alias(cache.versions["images"]["microcks"])
        self.assertEqual(alias, "localhost/greenapi/microcks-uber:1.16.0-native-aaaaaaaaaaaa")
        self.assertEqual(outcome["restored"]["images"]["microcks"], alias)
        self.assertEqual(cache.ensure_image(runtime, "microcks", pull=False), alias)
        self.assertNotIn("pull", store.verbs())
        self.assertEqual(cache.agent_jar(download=False).read_bytes(), AGENT_BYTES)
        self.assertTrue((cache.root / "wheels" / "PyYAML-6.0.2-cp312-none-any.whl").is_file())
        self.assertEqual((cache.root / "files" / "lab-notes.txt").read_text(), "checkpoint list")
        self.assertTrue((cache.root / "files" / "fallback" / "conf" / "journeys-report.json").is_file())
        bundle_state = cache.state()["bundle"]  # what greenapi doctor --lab reports (P13-T01)
        self.assertEqual(bundle_state["images"], ["collector", "microcks"])
        self.assertEqual(bundle_state["files"], ["lab-notes.txt", "fallback"])
        self.assertEqual(bundle_state["versions_lock_sha256"], manifest["versions_lock_sha256"])

    def test_import_into_podman_compares_bare_image_ids(self) -> None:
        _, _, bundle = self.exported()
        store, runtime, cache = self.offline(FakeStore(podman=True))
        import_bundle(cache, runtime, bundle)
        alias = local_alias(cache.versions["images"]["collector"])
        self.assertEqual(cache.ensure_image(runtime, "collector", pull=False), alias)
        self.assertTrue(same_image_id("sha256:ABC", "abc"))
        self.assertFalse(same_image_id(None, "abc"))

    def test_alias_is_refused_once_its_image_id_changes(self) -> None:
        _, _, bundle = self.exported()
        store, runtime, cache = self.offline()
        import_bundle(cache, runtime, bundle)
        alias = local_alias(cache.versions["images"]["microcks"])
        store.refs[alias] = "sha256:" + "f" * 64
        self.assertIsNone(cache.verified_alias(runtime, "microcks"))
        with self.assertRaises(EnvironmentProblem):
            cache.ensure_image(runtime, "microcks", pull=False)

    def rewrite(self, bundle: Path, change) -> Path:
        members = {}
        with tarfile.open(bundle) as archive:
            for member in archive.getmembers():
                members[member.name] = archive.extractfile(member).read()
        change(members)
        target = self.root / "tampered.tar"
        with tarfile.open(target, "w") as archive:
            for name, data in members.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
        return target

    def assert_nothing_restored(self, store: FakeStore, cache: ArtefactCache) -> None:
        self.assertNotIn("load", store.verbs())
        self.assertFalse(cache.agent_path.exists())
        self.assertFalse(cache.state_path.exists())

    def test_checksum_mismatch_refuses_the_whole_bundle(self) -> None:
        _, _, bundle = self.exported()
        tampered = self.rewrite(bundle, lambda members: members.update({
            "agents/opentelemetry-javaagent-0.0-test.jar": b"tampered agent"}))
        store, runtime, cache = self.offline()
        with self.assertRaises(BundleError) as refused:
            import_bundle(cache, runtime, tampered)
        self.assertEqual(refused.exception.exit_code, EXIT_INVALID_INPUT)
        self.assertIn("checksum", str(refused.exception))
        self.assert_nothing_restored(store, cache)

    def test_image_digest_not_pinned_by_this_release_is_refused(self) -> None:
        _, _, bundle = self.exported()
        pins = versions()
        pins["images"]["microcks"]["digest"] = "sha256:" + "d" * 64
        store, runtime, cache = self.offline(pins=pins)
        with self.assertRaises(BundleError) as refused:
            import_bundle(cache, runtime, bundle)
        self.assertIn("digest", str(refused.exception))
        self.assert_nothing_restored(store, cache)

    def test_agent_checksum_not_pinned_by_this_release_is_refused(self) -> None:
        _, _, bundle = self.exported()
        pins = versions()
        pins["java_agent"]["sha256"] = "0" * 64
        store, runtime, cache = self.offline(pins=pins)
        with self.assertRaises(BundleError) as refused:
            import_bundle(cache, runtime, bundle)
        self.assertIn("Java agent", str(refused.exception))
        self.assert_nothing_restored(store, cache)

    def test_unsafe_or_unlisted_entries_are_refused(self) -> None:
        _, _, bundle = self.exported()
        cases = {
            "../escape.txt": "unsafe path",
            "/etc/greenapi.txt": "unsafe path",
            "images/extra.tar": "not listed",
            "scripts/run.sh": "not expected",
        }
        for name, message in cases.items():
            with self.subTest(name=name):
                tampered = self.rewrite(bundle, lambda members: members.update({name: b"x"}))
                store, runtime, cache = self.offline()
                with self.assertRaises(BundleError) as refused:
                    import_bundle(cache, runtime, tampered)
                self.assertIn(message, str(refused.exception))
                self.assert_nothing_restored(store, cache)

    def test_links_in_the_bundle_are_refused(self) -> None:
        bundle = self.root / "link.tar"
        with tarfile.open(bundle, "w") as archive:
            info = tarfile.TarInfo("files/passwd")
            info.type = tarfile.SYMTYPE
            info.linkname = "/etc/passwd"
            archive.addfile(info)
        store, runtime, cache = self.offline()
        with self.assertRaises(BundleError) as refused:
            import_bundle(cache, runtime, bundle)
        self.assertIn("not a regular file", str(refused.exception))

    def test_loaded_image_with_another_id_is_not_tagged(self) -> None:
        _, _, bundle = self.exported()
        store, runtime, cache = self.offline(FakeStore(load_id="sha256:" + "e" * 64))
        with self.assertRaises(BundleError) as refused:
            import_bundle(cache, runtime, bundle)
        self.assertIn("not tagged", str(refused.exception))
        self.assertNotIn("tag", store.verbs())

    def test_missing_or_unreadable_bundle_is_invalid_input(self) -> None:
        store, runtime, cache = self.offline()
        with self.assertRaises(Exception) as missing:
            import_bundle(cache, runtime, self.root / "missing.tar")
        self.assertEqual(missing.exception.exit_code, EXIT_INVALID_INPUT)
        garbage = self.root / "garbage.tar"
        garbage.write_bytes(b"not a tar archive at all")
        with self.assertRaises(BundleError):
            import_bundle(cache, runtime, garbage)

    def test_export_needs_the_prefetch_first(self) -> None:
        store, runtime, cache = self.offline()
        with self.assertRaises(EnvironmentProblem) as missing:
            export_bundle(cache, runtime, self.root / "bundle.tar")
        self.assertIn("prefetch", missing.exception.describe())
        self.assertFalse((self.root / "bundle.tar").exists())


class PrefetchCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cwd = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, self.cwd)

    def run_cli(self, *argv: str, cache: Path, runtime=None, pins=None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        environment = {**os.environ, "GREENAPI_CACHE_DIR": str(cache)}
        with mock.patch.dict(os.environ, environment, clear=True), \
                mock.patch("greenapi.observers.containers.detect_runtime", return_value=runtime), \
                mock.patch("greenapi.observers.containers.load_versions", return_value=pins or versions()), \
                mock.patch("greenapi.observers.containers.urllib.request.urlopen", opener_for(AGENT_BYTES)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_prefetch_export_and_import_from_the_command_line(self) -> None:
        online = ContainerRuntime("docker", ["docker"], FakeStore())
        code, out, err = self.run_cli("prefetch", "--skip-wheels", cache=self.root / "a", runtime=online)
        self.assertEqual(code, 0, err)
        self.assertIn("Cache ready", out)
        bundle = self.root / "bundle.tar"
        code, out, err = self.run_cli("prefetch", "--export", str(bundle), cache=self.root / "a", runtime=online)
        self.assertEqual(code, 0, err)
        self.assertIn("images/microcks.tar", out)
        offline = ContainerRuntime("docker", ["docker"], FakeStore())
        code, out, err = self.run_cli("prefetch", "--import", str(bundle), cache=self.root / "b", runtime=offline)
        self.assertEqual(code, 0, err)
        self.assertIn("restored as localhost/greenapi/microcks-uber", out)

    def test_import_refusal_and_missing_runtime_exit_codes(self) -> None:
        code, _, err = self.run_cli("prefetch", "--import", "missing.tar", cache=self.root / "c")
        self.assertEqual(code, EXIT_INVALID_INPUT)
        self.assertIn("does not exist", err)
        code, _, err = self.run_cli("prefetch", "--skip-wheels", cache=self.root / "c", runtime=None)
        self.assertEqual(code, EXIT_ENVIRONMENT)
        self.assertIn("Docker or Podman", err)


if __name__ == "__main__":
    unittest.main()
