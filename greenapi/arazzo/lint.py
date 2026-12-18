"""Optional Arazzo lint with Spectral's ``spectral:arazzo`` ruleset (P05-T04).

Lint findings are warnings: they never change an exit code. Without Spectral
the notice is "skipped"; a document Spectral does not recognise (Arazzo 1.1.0
may not be matched by its 1.0.x format detection) gives "not linted".
"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field
from importlib.resources import as_file, files
from pathlib import Path
from typing import Any, Callable, Sequence

UNRECOGNISED_MARKERS = (
    "does not match any of the registered formats",
    "no ruleset",
    "unrecognized format",
    "unknown format",
)


@dataclass
class LintNotice:
    file: str
    status: str  # skipped | not-linted | ok | warnings
    message: str
    findings: list[dict[str, Any]] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {"file": self.file, "status": self.status, "message": self.message, "findings": self.findings}


def ruleset_path(root: Path | None = None) -> Path:
    if root is not None and (root / ".spectral-arazzo.yml").is_file():
        return root / ".spectral-arazzo.yml"
    candidate = Path(__file__).resolve().parents[2] / ".spectral-arazzo.yml"
    if candidate.is_file():
        return candidate
    with as_file(files("greenapi.resources").joinpath("spectral-arazzo.yml")) as packaged:
        return Path(packaged)


def lint_arazzo(
    documents: Sequence[Path],
    *,
    spectral: str | None = None,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    ruleset: Path | None = None,
) -> list[LintNotice]:
    command = spectral if spectral is not None else shutil.which("spectral")
    if not command:
        return [LintNotice(Path(d).name, "skipped", "Spectral is not installed; Arazzo lint skipped.") for d in documents]
    rules = ruleset or ruleset_path()
    notices = []
    for document in documents:
        name = Path(document).name
        try:
            result = runner(
                [command, "lint", str(document), "--ruleset", str(rules), "--format", "json", "--quiet"],
                capture_output=True, text=True, timeout=120,
            )
        except (OSError, subprocess.SubprocessError) as error:
            notices.append(LintNotice(name, "skipped", f"Spectral could not run: {error}"))
            continue
        output = (result.stdout or "").strip()
        errors = (result.stderr or "").lower()
        try:
            findings = json.loads(output) if output.startswith("[") else []
        except json.JSONDecodeError:
            findings = []
        if any(marker in errors or marker in output.lower() for marker in UNRECOGNISED_MARKERS) and not findings:
            notices.append(LintNotice(name, "not-linted", "Spectral did not recognise this Arazzo version; not linted."))
            continue
        simplified = [
            {
                "code": item.get("code"),
                "message": item.get("message"),
                "path": "/".join(str(p) for p in item.get("path") or []),
                "severity": {0: "error", 1: "warning", 2: "info", 3: "hint"}.get(item.get("severity"), "warning"),
            }
            for item in findings
            if isinstance(item, dict)
        ]
        if simplified:
            notices.append(LintNotice(name, "warnings", f"{len(simplified)} Spectral finding(s) (warnings only).", simplified))
        else:
            notices.append(LintNotice(name, "ok", "No Spectral finding."))
    return notices
