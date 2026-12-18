"""``greenapi prefetch`` and the offline bundle (P10-T03, FR-023, NFR-014).

``prefetch`` fills the artefact cache: the pinned images pulled by digest, the
OpenTelemetry Java agent checked by SHA-256 and, when possible, the wheels of
PyYAML and of the tool. ``--export FILE`` writes one tar archive with a
``manifest.json`` that lists every entry with its SHA-256; ``--import FILE``
checks each entry against the manifest and against the pins of this release
(``versions.lock.json``) before restoring anything, and refuses the bundle
otherwise.

Images are saved by image ID: ``save``/``load`` do not keep the registry
digest, so a restored image gets a local alias (``localhost/greenapi/...``)
and its image ID is recorded in the cache state. The cache accepts the alias
only while the image behind it still has that ID.
"""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from greenapi import __version__
from greenapi.errors import EnvironmentProblem, InputError
from greenapi.observers.containers import ArtefactCache, ContainerRuntime, image_reference, sha256_file

BUNDLE_SCHEMA = "greenapi.bundle/v1"
RUN_IMAGES = ("microcks", "collector")
MAX_MEMBER_BYTES = 8 * 1024**3
ALLOWED_PREFIXES = ("images/", "agents/", "wheels/", "files/")


class BundleError(InputError):
    """A bundle that does not match its manifest or the pins of this release (exit 5)."""


@dataclass
class PrefetchResult:
    images: dict[str, str] = field(default_factory=dict)
    agent: Path | None = None
    wheels: list[Path] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def bundle_services(versions: Mapping[str, Any]) -> list[str]:
    """Images flagged ``bundle: true`` in versions.lock.json (the run images by default)."""

    images = versions.get("images") or {}
    flagged = [name for name, pin in images.items() if isinstance(pin, Mapping) and pin.get("bundle")]
    return flagged or [name for name in RUN_IMAGES if name in images]


def local_alias(pin: Mapping[str, Any]) -> str:
    name = str(pin["image"]).rsplit("/", 1)[-1]
    digest = str(pin["digest"]).split(":", 1)[-1][:12]
    return f"localhost/greenapi/{name}:{pin['tag']}-{digest}"


def same_image_id(left: str | None, right: str | None) -> bool:
    """Docker prints ``sha256:<hex>``, Podman the bare hex."""

    if not left or not right:
        return False
    return left.split(":", 1)[-1].lower() == right.split(":", 1)[-1].lower()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def versions_lock_digest(cache: ArtefactCache) -> str:
    return _sha256_bytes(json.dumps(cache.versions, sort_keys=True).encode("utf-8"))


def _record_image(cache: ArtefactCache, service: str, image_id: str | None, *, alias: str | None = None) -> None:
    state = cache.state()
    images = state.setdefault("images", {})
    pin = cache.versions["images"][service]
    entry = images.setdefault(service, {})
    entry.update({"reference": image_reference(pin), "digest": pin["digest"], "image_id": image_id})
    if alias:
        entry["alias"] = alias
    cache.save_state(state)


def download_wheels(cache: ArtefactCache, *, runner: Callable[..., Any] = subprocess.run, source: Path | None = None) -> tuple[list[Path], list[str]]:
    """Best effort: PyYAML from the package index, the tool from its source tree."""

    target = cache.root / "wheels"
    target.mkdir(parents=True, exist_ok=True)
    problems: list[str] = []
    try:
        import yaml

        pyyaml = f"PyYAML=={yaml.__version__}"
    except ImportError:  # pragma: no cover - PyYAML is a dependency
        pyyaml = "PyYAML"
    commands = [[sys.executable, "-m", "pip", "download", "--only-binary=:all:", "--no-deps", "--dest", str(target), pyyaml]]
    if source is not None and (source / "pyproject.toml").is_file():
        commands.append([sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-build-isolation", "--wheel-dir", str(target), str(source)])
    for command in commands:
        try:
            result = runner(command, capture_output=True, text=True, timeout=600, check=False)
        except (OSError, subprocess.SubprocessError) as error:
            problems.append(f"{' '.join(command[3:5])}: {error}")
            continue
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip().splitlines()
            problems.append(f"pip {command[3]} failed: {detail[-1] if detail else result.returncode}")
    return sorted(target.glob("*.whl")), problems


def prefetch(
    cache: ArtefactCache,
    runtime: ContainerRuntime | None,
    *,
    services: Sequence[str] | None = None,
    agent: bool = True,
    wheels: bool = True,
    wheel_source: Path | None = None,
    runner: Callable[..., Any] = subprocess.run,
) -> PrefetchResult:
    result = PrefetchResult()
    services = bundle_services(cache.versions) if services is None else list(services)
    if services:
        if runtime is None:
            raise EnvironmentProblem(
                "No container runtime: the pinned images cannot be prefetched.",
                fix="Install and start Docker or Podman, then run greenapi prefetch again.",
            )
        for service in services:
            reference = cache.ensure_image(runtime, service, pull=True)
            pinned = image_reference(cache.versions["images"][service])
            _record_image(cache, service, runtime.image_id(reference), alias=None if reference == pinned else reference)
            result.images[service] = reference
    if agent:
        result.agent = cache.agent_jar(download=True)
    if wheels:
        result.wheels, problems = download_wheels(cache, runner=runner, source=wheel_source)
        result.problems.extend(problems)
    return result


def _add_file(archive: tarfile.TarFile, path: Path, name: str) -> dict[str, Any]:
    info = archive.gettarinfo(str(path), arcname=name)
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    info.mtime = 0
    with path.open("rb") as handle:
        archive.addfile(info, handle)
    return {"file": name, "sha256": sha256_file(path), "size": path.stat().st_size}


def _tar_directory(source: Path, target: Path) -> None:
    with tarfile.open(target, "w") as archive:
        for path in sorted(source.rglob("*")):
            if path.is_file() and not path.is_symlink():
                info = archive.gettarinfo(str(path), arcname=path.relative_to(source).as_posix())
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                info.mtime = 0
                with path.open("rb") as handle:
                    archive.addfile(info, handle)


def export_bundle(
    cache: ArtefactCache,
    runtime: ContainerRuntime | None,
    target: Path,
    *,
    services: Sequence[str] | None = None,
    include: Iterable[Path] = (),
    now: datetime | None = None,
) -> dict[str, Any]:
    """Write the offline bundle; every entry must already be in the cache (run prefetch first)."""

    target = Path(target)
    services = bundle_services(cache.versions) if services is None else list(services)
    entries: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="greenapi-bundle-") as scratch:
        work = Path(scratch)
        staged: list[tuple[Path, str, dict[str, Any]]] = []
        for service in services:
            if runtime is None:
                raise EnvironmentProblem("No container runtime: images cannot be exported.", fix="Install Docker or Podman.")
            pin = cache.versions["images"][service]
            reference = cache.ensure_image(runtime, service, pull=False)
            image_id = runtime.image_id(reference)
            if not image_id:
                raise EnvironmentProblem(f"The image {reference} has no ID: it cannot be exported.")
            saved = work / f"{service}.tar"
            runtime.save(image_id, saved)
            staged.append((saved, f"images/{service}.tar", {
                "kind": "image", "service": service, "image": pin["image"], "tag": pin["tag"],
                "digest": pin["digest"], "image_id": image_id,
            }))
        agent = cache.agent_jar(download=False)
        staged.append((agent, f"agents/{agent.name}", {"kind": "agent", "name": cache.versions["java_agent"]["name"],
                                                         "version": cache.versions["java_agent"]["version"]}))
        for wheel in sorted((cache.root / "wheels").glob("*.whl")):
            staged.append((wheel, f"wheels/{wheel.name}", {"kind": "wheel"}))
        for extra in include:
            extra = Path(extra)
            if not extra.exists():
                raise InputError(f"{extra} does not exist: it cannot be added to the bundle.")
            name = extra.name
            if extra.is_dir():
                packed = work / f"{name}.tar"
                _tar_directory(extra, packed)
                staged.append((packed, f"files/{name}.tar", {"kind": "directory", "name": name}))
            else:
                staged.append((extra, f"files/{name}", {"kind": "file", "name": name}))
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".part")
        with tarfile.open(partial, "w") as archive:
            for path, name, meta in staged:
                entries.append({**meta, **_add_file(archive, path, name)})
            manifest = {
                "schema": BUNDLE_SCHEMA,
                "created": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "tool": {"name": "greenapi", "version": __version__},
                "versions_lock_sha256": versions_lock_digest(cache),
                "entries": entries,
            }
            data = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
            info = tarfile.TarInfo("manifest.json")
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        partial.replace(target)
    return manifest


def _safe_members(archive: tarfile.TarFile) -> dict[str, tarfile.TarInfo]:
    members: dict[str, tarfile.TarInfo] = {}
    for member in archive.getmembers():
        name = member.name
        if not member.isfile():
            raise BundleError(f"Bundle entry {name!r} is not a regular file.")
        if name.startswith(("/", "\\")) or ".." in name.replace("\\", "/").split("/") or ":" in name:
            raise BundleError(f"Bundle entry {name!r} has an unsafe path.")
        if name != "manifest.json" and not name.startswith(ALLOWED_PREFIXES):
            raise BundleError(f"Bundle entry {name!r} is not expected in a greenapi bundle.")
        if member.size > MAX_MEMBER_BYTES:
            raise BundleError(f"Bundle entry {name!r} is too large.")
        if name in members:
            raise BundleError(f"Bundle entry {name!r} appears twice.")
        members[name] = member
    if "manifest.json" not in members:
        raise BundleError("The bundle has no manifest.json.")
    return members


def _check_entry(entry: Mapping[str, Any], cache: ArtefactCache, extracted: Path) -> None:
    name = str(entry.get("file") or "")
    path = extracted / name
    if not path.is_file():
        raise BundleError(f"Bundle entry {name!r} is listed in the manifest but missing.")
    actual = sha256_file(path)
    if actual != entry.get("sha256"):
        raise BundleError(f"Bundle entry {name!r} has checksum {actual}, the manifest says {entry.get('sha256')}: the bundle is refused.")
    kind = entry.get("kind")
    if kind == "image":
        pin = cache.versions["images"].get(str(entry.get("service")))
        if pin is None:
            raise BundleError(f"Bundle image {entry.get('service')!r} is not pinned by this release.")
        if entry.get("digest") != pin["digest"]:
            raise BundleError(
                f"Bundle image {entry.get('service')} has digest {entry.get('digest')}, this release pins {pin['digest']}: the bundle is refused."
            )
    if kind == "agent" and actual != cache.versions["java_agent"]["sha256"]:
        raise BundleError(
            f"Bundle Java agent has checksum {actual}, this release pins {cache.versions['java_agent']['sha256']}: the bundle is refused."
        )


def import_bundle(cache: ArtefactCache, runtime: ContainerRuntime | None, source: Path) -> dict[str, Any]:
    """Check every entry, then restore images, agent, wheels and files into the cache."""

    source = Path(source)
    if not source.is_file():
        raise InputError(f"{source} does not exist.", fix="Pass the file written by greenapi prefetch --export.")
    cache.root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="greenapi-import-", dir=cache.root) as scratch:
        extracted = Path(scratch)
        try:
            with tarfile.open(source, "r:*") as archive:
                members = _safe_members(archive)
                for name, member in members.items():
                    target = extracted / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    handle = archive.extractfile(member)
                    if handle is None:
                        raise BundleError(f"Bundle entry {name!r} cannot be read.")
                    with handle, target.open("wb") as out:
                        shutil.copyfileobj(handle, out)
        except tarfile.TarError as error:
            raise BundleError(f"{source} is not a readable bundle: {error}") from error
        try:
            manifest = json.loads((extracted / "manifest.json").read_text(encoding="utf-8"))
        except ValueError as error:
            raise BundleError(f"The bundle manifest is not valid JSON: {error}") from error
        if manifest.get("schema") != BUNDLE_SCHEMA:
            raise BundleError(f"The bundle manifest has schema {manifest.get('schema')!r}, expected {BUNDLE_SCHEMA}.")
        entries = [entry for entry in manifest.get("entries") or [] if isinstance(entry, Mapping)]
        listed = {str(entry.get("file")) for entry in entries}
        unlisted = sorted(set(members) - listed - {"manifest.json"})
        if unlisted:
            raise BundleError(f"Bundle entries not listed in the manifest: {', '.join(unlisted)}.")
        for entry in entries:
            _check_entry(entry, cache, extracted)
        restored: dict[str, Any] = {"images": {}, "agent": None, "wheels": [], "files": []}
        for entry in entries:
            path = extracted / str(entry["file"])
            kind = entry.get("kind")
            if kind == "image":
                if runtime is None:
                    raise EnvironmentProblem("No container runtime: the bundle images cannot be loaded.", fix="Install Docker or Podman.")
                service = str(entry["service"])
                expected = str(entry.get("image_id") or "")
                runtime.load(path)
                image_id = runtime.image_id(expected) or runtime.image_id(expected.split(":", 1)[-1])
                if not same_image_id(image_id, expected):
                    raise BundleError(
                        f"Bundle image {service} loaded with ID {image_id}, the manifest says {expected}: it is not tagged."
                    )
                alias = local_alias(cache.versions["images"][service])
                runtime.tag(str(image_id), alias)
                _record_image(cache, service, image_id, alias=alias)
                restored["images"][service] = alias
            elif kind == "agent":
                cache.agent_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, cache.agent_path)
                restored["agent"] = str(cache.agent_path)
            elif kind == "wheel":
                target = cache.root / "wheels" / path.name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
                restored["wheels"].append(str(target))
            elif kind in ("file", "directory"):
                target_dir = cache.root / "files"
                target_dir.mkdir(parents=True, exist_ok=True)
                name = str(entry.get("name") or path.name)
                if "/" in name or "\\" in name or name.startswith("."):
                    raise BundleError(f"Bundle file name {name!r} is unsafe.")
                if kind == "file":
                    shutil.copyfile(path, target_dir / name)
                else:
                    destination = target_dir / name
                    shutil.rmtree(destination, ignore_errors=True)
                    with tarfile.open(path, "r") as nested:
                        for member in _nested_members(nested):
                            out = destination / member.name
                            out.parent.mkdir(parents=True, exist_ok=True)
                            handle = nested.extractfile(member)
                            if handle is not None:
                                with handle, out.open("wb") as stream:
                                    shutil.copyfileobj(handle, stream)
                restored["files"].append(name)
        state = cache.state()
        state["bundle"] = {
            "imported_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tool": manifest.get("tool"),
            "versions_lock_sha256": manifest.get("versions_lock_sha256"),
            "images": sorted(restored["images"]),
            "files": list(restored["files"]),
        }
        cache.save_state(state)
    return {"manifest": manifest, "restored": restored}


def _nested_members(archive: tarfile.TarFile) -> list[tarfile.TarInfo]:
    members = []
    for member in archive.getmembers():
        name = member.name
        if not member.isfile():
            continue
        if name.startswith(("/", "\\")) or ".." in name.replace("\\", "/").split("/") or ":" in name:
            raise BundleError(f"Nested bundle entry {name!r} has an unsafe path.")
        members.append(member)
    return members
