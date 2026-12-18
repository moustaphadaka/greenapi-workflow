#!/usr/bin/env python3
"""Export the public greenapi tree (P03-T02, FR-031, NFR-006, D5).

The public repository is fed from one commit of this repository through the
allow-list of publish/manifest.yaml, never with this repository's history:

  python scripts/export-public.py
      dry run: list the files the public tree would hold, and their digest
  python scripts/export-public.py --out DIR
      also write that tree to DIR, which must be new or empty
  python scripts/export-public.py --push URL --confirm --record FILE [--tag vX.Y.Z]
      commit the tree once on top of the public branch and push it

Every run refuses the export when an allow-listed path is missing, when a
deny-listed path or string (internal documents, hosts, organisations,
internal-only options) is found, or when the built-in secret patterns match.
The push also needs --confirm, the approval of the dry-run list in the
changes record named by --record, as a line
  Approved export digest <digest> by <who> on <YYYY-MM-DD>
(the digest alone, for example a pasted dry-run result, is not an approval), a clean run of the
pinned secrets scanner (gitleaks, by digest from versions.lock.json, or a
local binary of the pinned version with --scanner binary) and the confirmed
licence reading in the manifest (P03-T01). It never forces a push: the new
commit's parent is the public branch's tip. The branches listed in the
manifest are exported from their own refs through the same checks.

Exit codes: 0 done; 1 refused: internal content or a secret was found;
2 invalid manifest or allow-list (missing path, collision, link);
3 push refused (no --confirm, digest not recorded, licence gate, scanner
unavailable or not pinned); 4 git or push failure.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

import yaml

EXIT_OK = 0
EXIT_LEAK = 1
EXIT_MANIFEST = 2
EXIT_REFUSED = 3
EXIT_GIT = 4

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = Path("publish/manifest.yaml")
SCHEMA = "greenapi.publish/v1"
MANIFEST_KEYS = {"schema", "include", "place", "exclude", "deny", "scanner", "licence", "branches"}

# High-confidence shapes only: test fixtures hold fake passwords and bearer
# values on purpose, the pinned scanner covers the rest before a push.
SECRET_PATTERNS = {
    "private key": re.compile(rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----"),
    "AWS access key": re.compile(rb"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})"),
    "Slack token": re.compile(rb"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    "Google API key": re.compile(rb"\bAIza[0-9A-Za-z_\-]{35}"),
    "Azure storage key": re.compile(rb"AccountKey=[A-Za-z0-9+/]{40,}"),
    "JSON web token": re.compile(rb"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    "API key (sk-)": re.compile(rb"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{32,}"),
}


class ExportError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class Entry:
    source: str
    mode: int
    data: bytes

    @property
    def executable(self) -> bool:
        return bool(self.mode & 0o111)


@dataclass
class Selection:
    ref: str
    commit: str
    files: dict[str, Entry] = field(default_factory=dict)  # public path -> entry
    problems: list[tuple[int, str]] = field(default_factory=list)

    @property
    def code(self) -> int:
        return max((code for code, _ in self.problems), default=EXIT_OK)

    def digest(self) -> str:
        """Names the exact tree: every public path, its mode and content."""
        hasher = hashlib.sha256()
        for path in sorted(self.files):
            entry = self.files[path]
            mode = "755" if entry.executable else "644"
            hasher.update(f"{path}\0{mode}\0{hashlib.sha256(entry.data).hexdigest()}\n".encode())
        return hasher.hexdigest()


# ---------------------------------------------------------------------------
# Manifest


def glob_pattern(pattern: str) -> re.Pattern[str]:
    """`dir/` is a folder and everything under it, `*` stays within a path
    segment, `**` crosses them."""
    folder = pattern.endswith("/")
    body = pattern.rstrip("/")
    regex, index = "", 0
    while index < len(body):
        if body.startswith("**/", index):
            regex, index = regex + "(?:.*/)?", index + 3
        elif body.startswith("**", index):
            regex, index = regex + ".*", index + 2
        elif body[index] == "*":
            regex, index = regex + "[^/]*", index + 1
        elif body[index] == "?":
            regex, index = regex + "[^/]", index + 1
        else:
            regex, index = regex + re.escape(body[index]), index + 1
    return re.compile(regex + ("/.+" if folder else "") + r"\Z")


def load_manifest(path: Path) -> dict:
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise ExportError(EXIT_MANIFEST, f"cannot read {path}: {error}") from error
    if not isinstance(document, dict) or document.get("schema") != SCHEMA:
        raise ExportError(EXIT_MANIFEST, f"{path} is not a {SCHEMA} manifest")
    unknown = sorted(set(document) - MANIFEST_KEYS)
    if unknown:
        raise ExportError(EXIT_MANIFEST, f"{path}: unknown key(s) {', '.join(unknown)}")
    for key in ("include", "exclude"):
        if not _strings(document.get(key, [])):
            raise ExportError(EXIT_MANIFEST, f"{path}: {key} must be a list of paths")
    if not document.get("include"):
        raise ExportError(EXIT_MANIFEST, f"{path}: include must list the exported paths")
    for item in document.get("place") or []:
        if not (isinstance(item, dict) and set(item) == {"from", "to"} and _strings([item["from"], item["to"]])):
            raise ExportError(EXIT_MANIFEST, f"{path}: each place entry needs from and to")
    deny = document.get("deny") or {}
    if not (isinstance(deny, dict) and _strings(deny.get("paths", [])) and _strings(deny.get("strings", []))):
        raise ExportError(EXIT_MANIFEST, f"{path}: deny needs paths and strings lists")
    for item in document.get("branches") or []:
        if not (isinstance(item, dict) and set(item) == {"name", "ref"} and _strings([item["name"], item["ref"]])):
            raise ExportError(EXIT_MANIFEST, f"{path}: each branch needs name and ref")
    return document


def _strings(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and item.strip() for item in value)


# ---------------------------------------------------------------------------
# Selection


def git(root: Path, *args: str, check: bool = True, env: dict | None = None) -> subprocess.CompletedProcess:
    completed = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, check=False, env=env
    )
    if check and completed.returncode != 0:
        message = completed.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} failed"
        raise ExportError(EXIT_GIT, message)
    return completed


def committed_files(root: Path, ref: str) -> tuple[str, dict[str, tarfile.TarInfo], tarfile.TarFile]:
    commit = git(root, "rev-parse", "--verify", f"{ref}^{{commit}}").stdout.decode().strip()
    archive = git(root, "archive", "--format=tar", commit).stdout
    bundle = tarfile.open(fileobj=io.BytesIO(archive))
    members = {member.name: member for member in bundle.getmembers() if not member.isdir()}
    return commit, members, bundle


def select(root: Path, manifest: dict, ref: str) -> Selection:
    commit, members, bundle = committed_files(root, ref)
    selection = Selection(ref=ref, commit=commit)
    excluded = [glob_pattern(pattern) for pattern in manifest.get("exclude") or []]

    def take(source: str, public: str) -> None:
        if any(pattern.match(source) for pattern in excluded):
            return
        member = members[source]
        if not member.isfile():
            selection.problems.append((EXIT_MANIFEST, f"{source}: links and special files are not exported"))
            return
        if public in selection.files and selection.files[public].source != source:
            selection.problems.append((EXIT_MANIFEST, f"{public}: both {selection.files[public].source} and {source} would land here"))
            return
        data = bundle.extractfile(member).read()
        selection.files[public] = Entry(source=source, mode=member.mode, data=data)

    for pattern in manifest["include"]:
        regex = glob_pattern(pattern)
        matched = sorted(name for name in members if regex.match(name))
        if not matched:
            selection.problems.append((EXIT_MANIFEST, f"allow-listed path {pattern} is missing from {ref}"))
        for name in matched:
            take(name, name)
    for item in manifest.get("place") or []:
        source, target = item["from"], item["to"]
        if source.endswith("/") != target.endswith("/"):
            selection.problems.append((EXIT_MANIFEST, f"place {source} -> {target}: a folder goes to a folder"))
            continue
        if source.endswith("/"):
            matched = sorted(name for name in members if name.startswith(source))
            pairs = [(name, target + name[len(source):]) for name in matched]
        else:
            pairs = [(source, target)] if source in members else []
        if not pairs:
            selection.problems.append((EXIT_MANIFEST, f"export-only path {source} is missing from {ref}"))
        for name, public in pairs:
            take(name, public)
    check_deny(selection, manifest)
    check_secrets(selection)
    return selection


def check_deny(selection: Selection, manifest: dict) -> None:
    deny = manifest.get("deny") or {}
    patterns = [(pattern, glob_pattern(pattern)) for pattern in deny.get("paths") or []]
    needles = [(text, text.lower().encode("utf-8")) for text in deny.get("strings") or []]
    for public, entry in sorted(selection.files.items()):
        for pattern, regex in patterns:
            if regex.match(public) or regex.match(entry.source):
                selection.problems.append((EXIT_LEAK, f"{public}: deny-listed path ({pattern})"))
        lowered = entry.data.lower()
        for text, needle in needles:
            position = lowered.find(needle)
            if position >= 0:
                line = entry.data.count(b"\n", 0, position) + 1
                selection.problems.append((EXIT_LEAK, f"{public}:{line}: deny-listed string {text!r}"))


def check_secrets(selection: Selection) -> None:
    for public, entry in sorted(selection.files.items()):
        for label, regex in SECRET_PATTERNS.items():
            match = regex.search(entry.data)
            if match:
                line = entry.data.count(b"\n", 0, match.start()) + 1
                # The value itself is never printed.
                selection.problems.append((EXIT_LEAK, f"{public}:{line}: looks like a secret ({label})"))


def write_tree(selection: Selection, target: Path) -> None:
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise ExportError(EXIT_MANIFEST, f"{target} must be a new or empty folder")
    for public, entry in sorted(selection.files.items()):
        path = target / public
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(entry.data)
        path.chmod(0o755 if entry.executable else 0o644)


# ---------------------------------------------------------------------------
# Push gates


def check_licence(manifest: dict) -> None:
    licence = manifest.get("licence") or {}
    complete = licence.get("confirmed") is True and all(
        str(licence.get(key) or "").strip() for key in ("reading", "approved_by", "date")
    )
    if not complete:
        raise ExportError(
            EXIT_REFUSED,
            "licence gate: the push waits for the confirmed licence reading (P03-T01); "
            "set licence.confirmed, reading, approved_by and date in the manifest",
        )


# An approval names the digest, who approved it and when; a digest written anywhere else
# in the record (for example a pasted dry-run result) approves nothing.
APPROVAL = re.compile(
    r"^[\s>*-]*approved export digest:?\s+`?(?P<digest>[0-9a-f]{64})`?\s+by\s+(?P<by>\S.*?)\s+on\s+(?P<date>\d{4}-\d{2}-\d{2})\b",
    re.IGNORECASE | re.MULTILINE,
)


def approved_digests(text: str) -> set[str]:
    return {match["digest"].lower() for match in APPROVAL.finditer(text)}


def check_record(record: Path | None, digests: list[str]) -> None:
    if record is None:
        raise ExportError(EXIT_REFUSED, "--record must name the changes record holding the approved dry-run digest")
    try:
        text = record.read_text(encoding="utf-8")
    except OSError as error:
        raise ExportError(EXIT_REFUSED, f"cannot read the changes record {record}: {error}") from error
    approved = approved_digests(text)
    for digest in digests:
        if digest not in approved:
            raise ExportError(
                EXIT_REFUSED,
                f"the dry-run digest {digest} is not approved in {record}: review the dry-run list, then add the line "
                f"'Approved export digest {digest} by <who> on <YYYY-MM-DD>'",
            )


def scanner_pin(root: Path, manifest: dict) -> dict:
    scanner = manifest.get("scanner") or {}
    lock_path = root / str(scanner.get("lock") or "greenapi/resources/versions.lock.json")
    try:
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        pin = lock["images"][scanner.get("entry") or "secrets_scanner"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ExportError(EXIT_REFUSED, f"no pinned secrets scanner in {lock_path}: {error}") from error
    if not (pin.get("image") and pin.get("tag") and str(pin.get("digest", "")).startswith("sha256:")):
        raise ExportError(EXIT_REFUSED, "the secrets scanner must be pinned by image, tag and digest")
    return pin


def run_scanner(kind: str, pin: dict, tree: Path) -> None:
    """Any finding blocks the push; a scanner that cannot run blocks it too."""
    if kind == "binary":
        binary = shutil.which("gitleaks")
        if not binary:
            raise ExportError(EXIT_REFUSED, "gitleaks is not on PATH (--scanner binary)")
        version = subprocess.run([binary, "version"], capture_output=True, text=True, check=False).stdout.strip()
        if version.lstrip("v") != str(pin["tag"]).lstrip("v"):
            raise ExportError(EXIT_REFUSED, f"gitleaks {version or '?'} is not the pinned {pin['tag']}")
        argv = [binary, "dir", str(tree), "--redact", "--no-banner"]
    else:
        runtime = next(
            (
                name
                for name in ("docker", "podman")
                if shutil.which(name)
                and subprocess.run([name, "info"], capture_output=True, check=False).returncode == 0
            ),
            None,
        )
        if runtime is None:
            raise ExportError(EXIT_REFUSED, "no container runtime answers for the pinned scanner; use --scanner binary with gitleaks " + str(pin["tag"]))
        image = f"{pin['image']}@{pin['digest']}"
        argv = [runtime, "run", "--rm", "--network", "none", "-v", f"{tree}:/scan:ro", image, "dir", "/scan", "--redact", "--no-banner"]
    completed = subprocess.run(argv, capture_output=True, text=True, check=False)
    if completed.returncode == 1:
        raise ExportError(EXIT_LEAK, "the secrets scanner found leaks:\n" + (completed.stdout + completed.stderr).strip())
    if completed.returncode != 0:
        raise ExportError(EXIT_REFUSED, "the secrets scanner did not run: " + (completed.stderr or completed.stdout).strip())


# ---------------------------------------------------------------------------
# Push


def publish(selection: Selection, url: str, branch: str, message: str, tag: str | None, stdout: TextIO) -> str:
    """One commit on top of the public branch, no internal history, no force."""
    with tempfile.TemporaryDirectory(prefix="greenapi-export-") as folder:
        work = Path(folder) / "tree"
        write_tree(selection, work)
        git(work, "init", "-q")
        # The exact bytes and modes that were reviewed: no line-ending
        # conversion, no ignore rules, executable bits set explicitly.
        git(work, "config", "core.autocrlf", "false")
        git(work, "add", "--force", "--all", ".")
        executables = sorted(path for path, entry in selection.files.items() if entry.executable)
        if executables:
            git(work, "update-index", "--chmod=+x", "--", *executables)
        tree = git(work, "write-tree").stdout.decode().strip()
        parent = None
        if git(work, "fetch", "-q", url, f"refs/heads/{branch}", check=False).returncode == 0:
            parent = git(work, "rev-parse", "FETCH_HEAD").stdout.decode().strip()
        if parent and git(work, "rev-parse", f"{parent}^{{tree}}").stdout.decode().strip() == tree:
            commit = parent
            print(f"{branch}: the public tree is already up to date", file=stdout)
        else:
            parents = ["-p", parent] if parent else []
            commit = git(work, "commit-tree", tree, *parents, "-m", message).stdout.decode().strip()
            git(work, "push", "-q", url, f"{commit}:refs/heads/{branch}")
            print(f"{branch}: pushed {commit[:12]} ({len(selection.files)} files)", file=stdout)
        if tag:
            git(work, "push", "-q", url, f"{commit}:refs/tags/{tag}")
            print(f"{branch}: tagged {tag}", file=stdout)
        return commit


# ---------------------------------------------------------------------------
# Command line


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="export-public", description="Export the public greenapi tree through the allow-list.")
    parser.add_argument("--root", type=Path, default=ROOT, help="repository to export from (default: this one)")
    parser.add_argument("--manifest", type=Path, default=MANIFEST, help=f"manifest, relative to the root (default: {MANIFEST})")
    parser.add_argument("--ref", default="HEAD", help="commit to export (default: HEAD)")
    parser.add_argument("--out", type=Path, help="write the public tree to this new or empty folder")
    parser.add_argument("--push", metavar="URL", help="public repository to push to")
    parser.add_argument("--branch", default="main", help="public branch (default: main)")
    parser.add_argument("--tag", help="release tag to push with the commit")
    parser.add_argument("--message", help="commit message (default: greenapi <tag or ref>)")
    parser.add_argument("--confirm", action="store_true", help="really push (after reviewing the dry-run list)")
    parser.add_argument("--record", type=Path, help="changes record holding the approved dry-run digest")
    parser.add_argument("--scanner", choices=("container", "binary"), default="container", help="how to run the pinned gitleaks")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None) -> int:
    args = parse_args(list(sys.argv[1:] if argv is None else argv))
    stdout = stdout or sys.stdout
    stderr = stderr or sys.stderr
    root = args.root.resolve()
    try:
        manifest = load_manifest(args.manifest if args.manifest.is_absolute() else root / args.manifest)
        selections = [select(root, manifest, args.ref)]
        branches = manifest.get("branches") or []
        if args.push:
            selections += [select(root, manifest, item["ref"]) for item in branches]
        code = EXIT_OK
        for selection, name in zip(selections, [args.branch] + [item["name"] for item in branches]):
            for problem_code, problem in selection.problems:
                print(f"{name} ({selection.ref}): {problem}", file=stderr)
            code = max(code, selection.code)
        main_selection = selections[0]
        if not args.push:
            for path in sorted(main_selection.files):
                print(path, file=stdout)
        print(
            f"{len(main_selection.files)} files from {main_selection.commit[:12]}, digest {main_selection.digest()}",
            file=stdout if not args.push else stderr,
        )
        if code != EXIT_OK:
            print("export refused", file=stderr)
            return code
        if args.out:
            write_tree(main_selection, args.out)
            print(f"tree written to {args.out}", file=stdout)
        if not args.push:
            return EXIT_OK
        if not args.confirm:
            raise ExportError(EXIT_REFUSED, "push refused without --confirm: review the dry-run list first")
        check_licence(manifest)
        check_record(args.record, [selection.digest() for selection in selections])
        pin = scanner_pin(root, manifest)
        for selection in selections:
            with tempfile.TemporaryDirectory(prefix="greenapi-scan-") as folder:
                tree = Path(folder) / "tree"
                write_tree(selection, tree)
                run_scanner(args.scanner, pin, tree)
        message = args.message or f"greenapi {args.tag or args.ref}"
        publish(main_selection, args.push, args.branch, message, args.tag, stdout)
        for selection, item in zip(selections[1:], branches):
            publish(selection, args.push, item["name"], f"{message} ({item['name']})", None, stdout)
        return EXIT_OK
    except ExportError as error:
        print(str(error), file=stderr)
        return error.code


if __name__ == "__main__":
    sys.exit(main())
