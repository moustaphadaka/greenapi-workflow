#!/usr/bin/env python3
"""Check the Devoxx France 2027 promise register (P12-T03, FR-029, PRM-28).

The register, docs/devoxx/promises.yaml, holds one entry per promise of the
CFP: a short verbatim quote, the formats, requirements and owning tasks, the
artefacts that implement it, how it is verified and its status.

Default mode checks, without running anything, that every quote still appears
in the CFP (French or English) or in a diagram, that every listed artefact
exists, that every test it names is still defined and that every entry
follows the register's rules, then prints the coverage matrix as Markdown.

--release   also runs every verification: the pytest node ids in one pytest
            process, then each command, compared with its expected exit code.
            It fails while a promise is neither `verified` with passing
            verifications nor an approved `not-applicable`, and lists every
            `not-applicable` entry with its reason and approval.
--write     writes docs/devoxx/promises.md instead of printing the matrix.
            Nothing is ever written without it.

Exit codes: 0 everything checks out; 1 a promise is unverified (release mode);
2 drift: a quote no longer appears in the CFP or a diagram, a listed artefact
or test is missing, or an entry breaks the register's rules (the highest code
wins).

The season-1 matrix (docs/PROMISES-COVERAGE.md, scripts/check-promises-coverage.py)
is separate and untouched by this script.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

try:
    import yaml
except ImportError:  # pragma: no cover - PyYAML is a dependency of greenapi
    yaml = None

EXIT_OK = 0
EXIT_UNVERIFIED = 1
EXIT_DRIFT = 2

ROOT = Path(__file__).resolve().parent.parent
REGISTER = Path("docs/devoxx/promises.yaml")
MATRIX = Path("docs/devoxx/promises.md")
SOURCE_DIRS = (Path("docs/cfp"), Path("docs/cfp/diagrams"), Path("."))
SCHEMA = "greenapi.promises/v1"

STATUSES = ("planned", "spike-confirmed", "implemented", "verified", "not-applicable")
REASONS = ("lab-not-accepted", "microcks-2-not-released", "spike-failed", "cut-line")
FORMATS = {
    "C": "Conférence",
    "T": "Tools-in-Action",
    "L": "Hands-on Lab",
    "N": "notes and wording rules",
    "G": "diagrams",
    "S": "pre-submission checklist",
}
ENTRY_KEYS = {
    "id", "promise", "quotes", "formats", "requirements", "tasks", "artefacts",
    "verification", "status", "reason", "approval", "note",
}
ID_PATTERN = re.compile(r"^PRM-(\d{2})$")
WORKER_FLAG = "--pytest-worker"
DEFAULT_TIMEOUT = 1800


# ---------------------------------------------------------------------------
# Text of the CFP and the diagrams


_SPACES = re.compile(r"\s+")
_BLOCKQUOTE = re.compile(r"^[ \t]*>[ \t]?", re.M)


def normalise(text: str) -> str:
    """Compare text the way a reader sees it: Unicode spaces become plain
    spaces, runs of white space collapse, Markdown emphasis and code marks go."""
    text = unicodedata.normalize("NFC", text)
    text = "".join(" " if unicodedata.category(ch) == "Zs" else ch for ch in text)
    text = text.replace("**", "").replace("`", "")
    return _SPACES.sub(" ", text).strip()


def markdown_text(path: Path) -> str:
    return normalise(_BLOCKQUOTE.sub("", path.read_text(encoding="utf-8")))


def svg_text(path: Path) -> str:
    """Every <text> node in document order, one line after the other, so a
    sentence broken over two lines of a box still reads as one."""
    root = ET.parse(path).getroot()
    lines = []
    for element in root.iter():
        if isinstance(element.tag, str) and element.tag.rsplit("}", 1)[-1] == "text":
            lines.append("".join(element.itertext()))
    return normalise(" ".join(lines))


def find_source(root: Path, name: str) -> Path | None:
    for folder in SOURCE_DIRS:
        candidate = root / folder / name
        if candidate.is_file():
            return candidate
    return None


def load_sources(root: Path, names: list[str]) -> tuple[dict[str, str], list[str]]:
    texts: dict[str, str] = {}
    missing: list[str] = []
    for name in names:
        path = find_source(root, name)
        if path is None:
            missing.append(name)
            continue
        texts[name] = svg_text(path) if path.suffix.lower() == ".svg" else markdown_text(path)
    return texts, missing


# ---------------------------------------------------------------------------
# Register


@dataclass
class Problem:
    where: str
    kind: str
    message: str

    def __str__(self) -> str:
        return f"{self.where} {self.kind}: {self.message}"


@dataclass
class Outcome:
    label: str
    passed: bool
    detail: str = ""


@dataclass
class Promise:
    raw: dict
    found_in: dict[str, list[str]] = field(default_factory=dict)
    outcomes: list[Outcome] = field(default_factory=list)

    @property
    def id(self) -> str:
        return str(self.raw.get("id", "?"))

    @property
    def status(self) -> str:
        return str(self.raw.get("status", ""))

    @property
    def verifications(self) -> list[dict]:
        value = self.raw.get("verification") or []
        return value if isinstance(value, list) else []

    def approved_not_applicable(self) -> bool:
        approval = self.raw.get("approval")
        return (
            self.status == "not-applicable"
            and self.raw.get("reason") in REASONS
            and isinstance(approval, dict)
            and bool(str(approval.get("by") or "").strip())
            and _is_date(approval.get("date"))
        )

    def verified(self) -> bool:
        return (
            self.status == "verified"
            and bool(self.outcomes)
            and len(self.outcomes) == len(self.verifications)
            and all(outcome.passed for outcome in self.outcomes)
        )


def _is_date(value: object) -> bool:
    if isinstance(value, dt.date):
        return True
    try:
        dt.date.fromisoformat(str(value))
    except ValueError:
        return False
    return True


def _string_list(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and item.strip() for item in value)


def load_register(path: Path) -> dict:
    if yaml is None:  # pragma: no cover
        raise SystemExit("PyYAML is needed to read the register")
    with path.open(encoding="utf-8") as handle:
        document = yaml.safe_load(handle)
    if not isinstance(document, dict):
        raise ValueError("the register is not a mapping")
    return document


def validate(document: dict) -> tuple[list[Promise], list[Problem]]:
    problems: list[Problem] = []
    if document.get("schema") != SCHEMA:
        problems.append(Problem("register", "entry", f"schema must be {SCHEMA}"))
    if not _string_list(document.get("sources")) or not document.get("sources"):
        problems.append(Problem("register", "entry", "sources must list the CFP files and diagrams"))
    entries = document.get("promises")
    if not isinstance(entries, list) or not entries:
        problems.append(Problem("register", "entry", "promises must be a non-empty list"))
        return [], problems
    promises: list[Promise] = []
    numbers: list[int] = []
    seen: set[str] = set()
    for index, raw in enumerate(entries, start=1):
        if not isinstance(raw, dict):
            problems.append(Problem(f"entry {index}", "entry", "must be a mapping"))
            continue
        promise = Promise(raw)
        promises.append(promise)
        where = promise.id
        match = ID_PATTERN.match(where)
        if not match:
            problems.append(Problem(f"entry {index}", "entry", f"id {where!r} must look like PRM-01"))
        elif where in seen:
            problems.append(Problem(where, "entry", "id is used twice"))
        else:
            numbers.append(int(match.group(1)))
        seen.add(where)
        for key in sorted(set(raw) - ENTRY_KEYS):
            problems.append(Problem(where, "entry", f"unknown key {key!r}"))
        if not isinstance(raw.get("promise"), str) or not raw["promise"].strip():
            problems.append(Problem(where, "entry", "promise must be a sentence"))
        if not _string_list(raw.get("quotes")) or not raw.get("quotes"):
            problems.append(Problem(where, "entry", "quotes must list at least one quote"))
        formats = raw.get("formats")
        if not _string_list(formats) or not formats or set(formats) - set(FORMATS):
            problems.append(Problem(where, "entry", f"formats must be taken from {', '.join(FORMATS)}"))
        for key in ("requirements", "tasks"):
            if not _string_list(raw.get(key)) or not raw.get(key):
                problems.append(Problem(where, "entry", f"{key} must be a non-empty list"))
        artefacts = raw.get("artefacts", [])
        if not _string_list(artefacts):
            problems.append(Problem(where, "entry", "artefacts must be a list of paths"))
        else:
            for artefact in artefacts:
                if Path(artefact).is_absolute() or ".." in Path(artefact).parts:
                    problems.append(Problem(where, "entry", f"artefact {artefact!r} must be relative to the repository"))
        status = raw.get("status")
        if status not in STATUSES:
            problems.append(Problem(where, "entry", f"status must be one of {', '.join(STATUSES)}"))
        verifications = raw.get("verification")
        if verifications is None and status == "not-applicable":
            verifications = []
        if not isinstance(verifications, list) or (not verifications and status != "not-applicable"):
            problems.append(Problem(where, "entry", "verification must list a test or a command"))
        else:
            for item in verifications:
                problem = _verification_problem(item)
                if problem:
                    problems.append(Problem(where, "entry", problem))
        if status == "not-applicable":
            if raw.get("reason") not in REASONS:
                problems.append(Problem(where, "entry", f"not-applicable needs a reason among {', '.join(REASONS)}"))
            approval = raw.get("approval")
            if not (
                isinstance(approval, dict)
                and str(approval.get("by") or "").strip()
                and _is_date(approval.get("date"))
            ):
                problems.append(Problem(where, "entry", "not-applicable needs the user's approval: by and date"))
        elif "reason" in raw or "approval" in raw:
            problems.append(Problem(where, "entry", "reason and approval belong to not-applicable entries only"))
    expected = list(range(1, len(numbers) + 1))
    if numbers and sorted(numbers) != expected:
        missing = sorted(set(expected) - set(numbers))
        label = ", ".join(f"PRM-{number:02d}" for number in missing) or "the sequence"
        problems.append(Problem("register", "entry", f"ids must run from PRM-01 without gaps (missing {label})"))
    return promises, problems


def _verification_problem(item: object) -> str | None:
    if not isinstance(item, dict):
        return "each verification is a mapping with test, or command and exit"
    keys = set(item)
    if keys == {"test"}:
        test = item["test"]
        if not isinstance(test, str) or "::" not in test or not test.split("::", 1)[0].endswith(".py"):
            return f"test {test!r} must be a pytest node id (path.py::Class::test)"
        return None
    if keys == {"command", "exit"}:
        if not isinstance(item["command"], str) or not item["command"].strip():
            return "command must be a command line"
        if not isinstance(item["exit"], int) or isinstance(item["exit"], bool):
            return "exit must be the expected exit code"
        return None
    return "each verification is either {test} or {command, exit}"


# ---------------------------------------------------------------------------
# Checks


def check_quotes(promises: list[Promise], texts: dict[str, str]) -> list[Problem]:
    problems: list[Problem] = []
    for promise in promises:
        for quote in promise.raw.get("quotes") or []:
            if not isinstance(quote, str):
                continue
            needle = normalise(quote)
            places = [name for name, text in texts.items() if needle and needle in text]
            promise.found_in[quote] = places
            if not places:
                problems.append(Problem(promise.id, "quote", f"{quote!r} no longer appears in the CFP or the diagrams"))
    return problems


def check_artefacts(promises: list[Promise], root: Path) -> list[Problem]:
    problems: list[Problem] = []
    for promise in promises:
        artefacts = promise.raw.get("artefacts") or []
        for artefact in artefacts if isinstance(artefacts, list) else []:
            if isinstance(artefact, str) and not (root / artefact).exists():
                problems.append(Problem(promise.id, "artefact", f"{artefact} does not exist"))
    return problems


def check_test_ids(promises: list[Promise], root: Path) -> list[Problem]:
    """A test named by the register must still exist: its file, its class and
    its function (read, not imported, so nothing runs in default mode)."""
    problems: list[Problem] = []
    for promise in promises:
        for item in promise.verifications:
            test = item.get("test") if isinstance(item, dict) else None
            if not isinstance(test, str) or "::" not in test:
                continue
            path, *names = test.split("::")
            source = root / path
            if not source.is_file():
                problems.append(Problem(promise.id, "verification", f"{path} does not exist"))
                continue
            text = source.read_text(encoding="utf-8")
            for name in names:
                bare = name.split("[", 1)[0]
                if not re.search(rf"^\s*(?:class|def|async def)\s+{re.escape(bare)}\b", text, re.M):
                    problems.append(Problem(promise.id, "verification", f"{test}: {bare} is not defined in {path}"))
                    break
    return problems


def run_verifications(
    promises: list[Promise], root: Path, timeout: int, stderr: TextIO
) -> None:
    """Run every verification of the promises still to verify: the tests in
    one pytest process, then each command on its own."""
    pending = [promise for promise in promises if not promise.approved_not_applicable()]
    tests = sorted({item["test"] for promise in pending for item in promise.verifications if "test" in item})
    results = run_tests(tests, root, timeout, stderr) if tests else {}
    for promise in pending:
        for item in promise.verifications:
            if "test" in item:
                outcome = results.get(item["test"], "not run")
                promise.outcomes.append(Outcome(item["test"], outcome == "passed", outcome))
            else:
                promise.outcomes.append(run_command(item["command"], item["exit"], root, timeout))


def run_tests(node_ids: list[str], root: Path, timeout: int, stderr: TextIO) -> dict[str, str]:
    with tempfile.TemporaryDirectory(prefix="greenapi-promises-") as folder:
        report = Path(folder) / "outcomes.json"
        argv = [sys.executable, str(Path(__file__).resolve()), WORKER_FLAG, str(report), *node_ids]
        try:
            completed = subprocess.run(
                argv, cwd=root, capture_output=True, text=True, timeout=timeout, check=False
            )
        except subprocess.TimeoutExpired:
            print(f"tests did not finish within {timeout} s", file=stderr)
            return {}
        if not report.is_file():
            tail = (completed.stdout + completed.stderr).strip().splitlines()[-5:]
            print("the tests could not run: " + " / ".join(tail), file=stderr)
            return {}
        return json.loads(report.read_text(encoding="utf-8"))


def run_command(command: str, expected: int, root: Path, timeout: int) -> Outcome:
    argv = shlex.split(command)
    if argv and argv[0] in ("python", "python3"):
        argv[0] = sys.executable
    try:
        completed = subprocess.run(
            argv, cwd=root, capture_output=True, text=True, timeout=timeout, check=False
        )
    except FileNotFoundError:
        return Outcome(command, False, "command not found")
    except subprocess.TimeoutExpired:
        return Outcome(command, False, f"no answer within {timeout} s")
    if completed.returncode == expected:
        return Outcome(command, True, f"exit {completed.returncode}")
    return Outcome(command, False, f"exit {completed.returncode}, expected {expected}")


def _pytest_worker(report: str, node_ids: list[str]) -> int:
    """Runs inside the child process: one pytest session, one outcome per node
    id (a failed subtest or phase fails the test; a skip is not a pass)."""
    import pytest

    sys.path.insert(0, os.getcwd())
    outcomes: dict[str, str] = {}

    class Recorder:
        def pytest_runtest_logreport(self, report):  # noqa: N805 - pytest hook signature
            current = outcomes.get(report.nodeid)
            if report.failed:
                outcomes[report.nodeid] = "failed"
            elif report.skipped and current != "failed":
                outcomes[report.nodeid] = "skipped"
            elif report.when == "call" and report.passed and current is None:
                outcomes[report.nodeid] = "passed"

    code = pytest.main(["-q", "-p", "no:cacheprovider", *node_ids], plugins=[Recorder()])
    Path(report).write_text(json.dumps(outcomes, indent=1), encoding="utf-8")
    return int(code)


# ---------------------------------------------------------------------------
# Matrix


def _cell(value: object) -> str:
    if isinstance(value, list):
        value = ", ".join(str(item) for item in value)
    return str(value).replace("|", "\\|").replace("\n", " ")


def render_matrix(promises: list[Promise], register: str, release: bool) -> str:
    lines = [
        "# Devoxx France 2027 promise matrix",
        "",
        f"Generated by `scripts/check-devoxx-promises.py --write` from `{register}`; do not edit by hand.",
        "Formats: " + ", ".join(f"{code} {label}" for code, label in FORMATS.items()) + ".",
        "",
    ]
    header = ["Promise", "Formats", "Requirements", "Tasks", "Status", "Quoted in", "Verification"]
    if release:
        header.append("Result")
    lines.append("| " + " | ".join(header) + " |")
    lines.append("|" + "---|" * len(header))
    for promise in promises:
        raw = promise.raw
        places = sorted({place for found in promise.found_in.values() for place in found})
        verifications = []
        for item in promise.verifications:
            if "test" in item:
                verifications.append(f"`{item['test']}`")
            elif "command" in item:
                verifications.append(f"`{item['command']}` → {item.get('exit')}")
        row = [
            f"**{promise.id}** {_cell(raw.get('promise', ''))}",
            _cell(raw.get("formats") or []),
            _cell(raw.get("requirements") or []),
            _cell(raw.get("tasks") or []),
            _cell(promise.status),
            _cell(places) or "not found",
            "<br>".join(_cell(item) for item in verifications) or "none",
        ]
        if release:
            if promise.approved_not_applicable():
                row.append("not applicable")
            elif promise.verified():
                row.append("verified")
            else:
                failing = [f"{outcome.label.rsplit('::', 1)[-1]}: {outcome.detail}" for outcome in promise.outcomes if not outcome.passed]
                row.append(_cell("; ".join(failing) or f"status is {promise.status}"))
        lines.append("| " + " | ".join(row) + " |")
    counts: dict[str, int] = {}
    for promise in promises:
        counts[promise.status] = counts.get(promise.status, 0) + 1
    lines += [
        "",
        f"{len(promises)} promises: " + ", ".join(f"{counts[status]} {status}" for status in STATUSES if status in counts) + ".",
        "",
        "## Not applicable",
        "",
    ]
    not_applicable = [promise for promise in promises if promise.status == "not-applicable"]
    for promise in not_applicable:
        lines.append(f"* {promise.id}: {not_applicable_line(promise)}")
    if not not_applicable:
        lines.append("None.")
    return "\n".join(lines) + "\n"


def not_applicable_line(promise: Promise) -> str:
    approval = promise.raw.get("approval") if isinstance(promise.raw.get("approval"), dict) else {}
    return (
        f"{promise.raw.get('reason', 'no reason')}, approved by {approval.get('by') or 'nobody'}"
        f" on {approval.get('date') or 'no date'}"
    )


# ---------------------------------------------------------------------------
# Command line


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="check-devoxx-promises",
        description="Check the Devoxx France 2027 promise register against the CFP, the diagrams and the repository.",
    )
    parser.add_argument("--root", type=Path, default=ROOT, help="repository root (default: this script's repository)")
    parser.add_argument("--register", type=Path, default=REGISTER, help=f"register, relative to the root (default: {REGISTER})")
    parser.add_argument("--release", action="store_true", help="also run every verification; fail while a promise is unverified")
    parser.add_argument("--write", action="store_true", help=f"write {MATRIX} instead of printing the matrix")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="seconds allowed for the tests and for each command")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    stdout = stdout or sys.stdout
    stderr = stderr or sys.stderr
    if argv[:1] == [WORKER_FLAG]:
        return _pytest_worker(argv[1], argv[2:])
    args = parse_args(argv)
    root = args.root.resolve()
    register_path = args.register if args.register.is_absolute() else root / args.register
    try:
        document = load_register(register_path)
    except (OSError, ValueError, yaml.YAMLError) as error:
        print(f"register: cannot read {register_path}: {error}", file=stderr)
        return EXIT_DRIFT
    promises, problems = validate(document)
    sources = document.get("sources") if _string_list(document.get("sources")) else []
    texts, missing = load_sources(root, sources)
    for name in missing:
        problems.append(Problem("register", "source", f"{name} is in neither docs/cfp/, docs/cfp/diagrams/ nor the repository root"))
    problems += check_quotes(promises, texts)
    problems += check_artefacts(promises, root)
    problems += check_test_ids(promises, root)
    code = EXIT_DRIFT if problems else EXIT_OK
    for problem in problems:
        print(problem, file=stderr)

    if args.release and not problems:
        run_verifications(promises, root, args.timeout, stderr)
        for promise in promises:
            if promise.approved_not_applicable():
                print(f"{promise.id} not applicable: {not_applicable_line(promise)}", file=stderr)
            elif not promise.verified():
                failing = [f"{outcome.label} ({outcome.detail})" for outcome in promise.outcomes if not outcome.passed]
                reason = "; ".join(failing) if failing else f"status is {promise.status}"
                print(f"{promise.id} unverified: {reason}", file=stderr)
                code = max(code, EXIT_UNVERIFIED)
    elif args.release:
        print("release check skipped: fix the drift first", file=stderr)

    register_label = register_path.relative_to(root).as_posix() if register_path.is_relative_to(root) else str(register_path)
    matrix = render_matrix(promises, register_label, release=args.release and not problems)
    if args.write:
        if problems:
            print(f"{MATRIX} not written: the register drifted", file=stderr)
        else:
            target = root / MATRIX
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(matrix, encoding="utf-8")
            print(f"wrote {MATRIX}", file=stdout)
    else:
        stdout.write(matrix)

    verified = sum(1 for promise in promises if promise.verified() or promise.approved_not_applicable())
    summary = f"{len(promises)} promises, {len(problems)} drift"
    if args.release and not problems:
        summary += f", {verified} verified or not applicable, {len(promises) - verified} unverified"
    print(summary, file=stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
