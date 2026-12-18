"""The endpoints stage: the unchanged season-1 analyzer, inside the run folder (P06-T04).

The analyzer runs as a subprocess with ``--methods get`` (safe replay), its
dashboard switched off (it would write ``dashboard/index.html`` at the
repository root), ``--skip-spectral`` unless a ``spectral`` executable is on
PATH (so no ``npx`` or ``npm`` install is ever triggered) and never
``--enable-geoip``. A bearer token is read inside the child from the
environment variable named by ``target.auth.bearer_env``, through a
``runpy`` bootstrap, so no process command line carries it.

Exit code 1 of the analyzer is ambiguous (below its threshold file or an
error): the stage reads the written report instead of trusting the code.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from greenapi import season1
from greenapi.errors import EnvironmentProblem, InputError
from greenapi.openapi import load_document
from greenapi.safety import SafetyError, SafetyPolicy, host_allowed, host_of

BEARER_VARIABLE = "GREENAPI_BEARER_ENV"
BOOTSTRAP = (
    "import os, runpy, sys\n"
    "script = sys.argv[1]\n"
    "name = os.environ.get('" + BEARER_VARIABLE + "', '')\n"
    "token = os.environ.get(name, '') if name else ''\n"
    "sys.argv = [script, *sys.argv[2:]] + (['--bearer', token] if token else [])\n"
    "runpy.run_path(script, run_name='__main__')\n"
)
GREEN_ENDPOINT_RULES = ("DE11_pagination", "DE08_fields", "DE02_DE03_cache", "DE01_compression")
GREEN_API_RULES = ("DE06_delta", "range_206", "AR02_format_cbor", "LO01_observability", "US07_rate_limit")
GREEN_DEFINITION = (
    "Green: the season-1 total is at least endpoints.min_score, and every measured endpoint "
    "passes the per-endpoint season-1 rules that apply to it (DE11 pagination on collections, "
    "DE08 fields, DE02/DE03 ETag cache, DE01 compression). API-level rules (DE06, range 206, "
    "binary format, LO01, US07) count through the total; architecture rules AR01 to AR05 are "
    "not part of the definition."
)


def _is_url(value: str) -> bool:
    return "://" in value


def check_allowed(config: Mapping[str, Any], policy: SafetyPolicy) -> None:
    target = config["target"]["url"]
    if not host_allowed(target, policy.allow_hosts):
        raise SafetyError(
            f"Target {target} is not in safety.allow_hosts; the endpoints stage refuses it.",
            fix=f"Add {host_of(target)} to safety.allow_hosts if this target is safe to call.",
        )
    spec = config["target"].get("openapi")
    if spec and _is_url(spec) and not host_allowed(spec, policy.allow_hosts):
        raise SafetyError(
            f"Specification URL {spec} is not in safety.allow_hosts.",
            fix=f"Add {host_of(spec)} to safety.allow_hosts or point target.openapi to a local file.",
        )


def check_specification(config: Mapping[str, Any]) -> None:
    spec = config["target"].get("openapi")
    if not spec or _is_url(spec):
        if config["endpoints"].get("spec_only") and not spec:
            raise InputError(
                "endpoints.spec_only needs target.openapi.",
                fix="Set target.openapi to the API's OpenAPI file.",
            )
        return
    if not Path(spec).is_file():
        raise InputError(f"target.openapi {spec} does not exist.", fix="Fix target.openapi or remove it to use discovery.")
    load_document(spec)


def analyzer_arguments(config: Mapping[str, Any], output_dir: Path, *, spectral: bool) -> list[str]:
    endpoints = config["endpoints"]
    arguments: list[str] = []
    spec = config["target"].get("openapi")
    if endpoints.get("spec_only"):
        arguments += ["--swagger", str(spec), "--swagger-only"]
    else:
        arguments += ["--target", config["target"]["url"]]
        if spec:
            arguments += ["--swagger", str(spec)]
    arguments += [
        "--methods",
        "get",
        "--repeat",
        str(int(endpoints.get("repeat", 3))),
        "--appname",
        str(config["project"]["name"]),
        "--output-dir",
        str(output_dir),
        "--skip-dashboard",
    ]
    if endpoints.get("adr_dir"):
        arguments += ["--adr-dir", str(endpoints["adr_dir"])]
    if not spectral:
        arguments.append("--skip-spectral")
    return arguments


def analyzer_command(
    config: Mapping[str, Any],
    output_dir: Path,
    *,
    analyzer: Path,
    spectral: bool,
    python: str = sys.executable,
) -> tuple[list[str], dict[str, str]]:
    arguments = analyzer_arguments(config, output_dir, spectral=spectral)
    bearer_env = config["target"].get("auth", {}).get("bearer_env")
    if bearer_env:
        return [python, "-c", BOOTSTRAP, str(analyzer), *arguments], {BEARER_VARIABLE: str(bearer_env)}
    return [python, str(analyzer), *arguments], {}


def _candidates(report: Mapping[str, Any]) -> dict[tuple[str, str, str], Mapping[str, Any]]:
    mapping = report["report"]["green_score"].get("rule_resource_mapping") or {}
    found = {}
    for rule, entry in mapping.items():
        for candidate in (entry or {}).get("candidates") or []:
            found[(rule, str(candidate.get("method", "")).lower(), str(candidate.get("path", "")))] = candidate
    return found


def endpoint_results(report: Mapping[str, Any], min_score: float | None) -> tuple[list[dict[str, Any]], bool | None]:
    green_score = report["report"]["green_score"]
    candidates = _candidates(report)
    endpoints = []
    all_pass = True
    for key, rules in sorted((green_score.get("endpoint_rules") or {}).items()):
        method, _, path = key.partition(":")
        results = []
        for rule in rules:
            if rule.startswith("AR"):
                continue
            candidate = candidates.get((rule, method.lower(), path))
            results.append(
                {
                    "rule": rule,
                    "scope": "endpoint" if rule in GREEN_ENDPOINT_RULES else "api",
                    "passed": None if candidate is None else bool(candidate.get("matched")),
                    "reason": None if candidate is None else candidate.get("reason"),
                }
            )
        green = all(item["passed"] is not False for item in results if item["scope"] == "endpoint")
        all_pass = all_pass and green
        endpoints.append({"endpoint": f"{method.upper()} {path}", "rules": results, "green": green})
    if min_score is None:
        return endpoints, None
    return endpoints, bool(all_pass and green_score["total"] >= min_score)


def season1_adr_results(report: Mapping[str, Any]) -> list[dict[str, Any]]:
    adr = report["report"].get("adr") or {}
    results = []
    for item in adr.get("results") or []:
        results.append({**item, "origin": "season-1"})
    return results


def run_endpoints(
    config: Mapping[str, Any],
    run_dir: Path,
    *,
    policy: SafetyPolicy | None = None,
    analyzer: Path | None = None,
    which: Callable[[str], str | None] = shutil.which,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    environment: Mapping[str, str] | None = None,
    python: str = sys.executable,
    timeout_s: float = 900,
) -> dict[str, Any]:
    """Run the analyzer and the season-1 dashboard; return the report's ``endpoints`` block."""

    policy = policy or SafetyPolicy.from_config(config)
    if not config["endpoints"].get("spec_only"):
        check_allowed(config, policy)
    check_specification(config)
    output = run_dir / "endpoints"
    output.mkdir(parents=True, exist_ok=True)
    analyzer = analyzer or season1.season1_file(season1.ANALYZER)
    spectral = which("spectral") is not None
    command, extra_env = analyzer_command(config, output, analyzer=analyzer, spectral=spectral, python=python)
    env = {**(os.environ if environment is None else environment), **extra_env}
    log = run_dir / "logs" / "endpoints-analyzer.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        completed = runner(
            command,
            cwd=str(output),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise EnvironmentProblem(
            f"The season-1 analyzer did not finish within {timeout_s:g} s.",
            fix="Check that the target answers, or lower endpoints.repeat.",
        ) from error
    log.write_text((completed.stdout or "") + "\n--- stderr ---\n" + (completed.stderr or ""), encoding="utf-8")
    latest = output / "latest-report.json"
    if not latest.is_file():
        raise EnvironmentProblem(
            f"The season-1 analyzer wrote no report (exit {completed.returncode}).",
            fix=f"Read {log} for the analyzer output.",
        )
    try:
        report = json.loads(latest.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise EnvironmentProblem(f"The season-1 report {latest} is not valid JSON: {error}") from error

    dashboard = output / "index.html"
    render = [
        python,
        str(season1.season1_file(season1.DASHBOARD_GENERATOR)),
        "--report",
        str(latest),
        "--template",
        str(season1.season1_file(season1.DASHBOARD_TEMPLATE)),
        "--output",
        str(dashboard),
    ]
    adr_report = output / "adr-report.json"
    if adr_report.is_file():
        render += ["--adr-report", str(adr_report)]
    rendered = runner(render, cwd=str(output), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, check=False)
    min_score = config["endpoints"].get("min_score")
    green_score = report["report"]["green_score"]
    endpoints, green = endpoint_results(report, min_score)
    block: dict[str, Any] = {
        "status": "ok",
        "score": {"total": green_score["total"], "max": green_score["max"]},
        "min_score": min_score,
        "report": "endpoints/latest-report.json",
        "dashboard": "endpoints/index.html" if rendered.returncode == 0 and dashboard.is_file() else None,
        "spectral": "ok" if spectral else "skipped",
        "grade": green_score.get("grade"),
        "endpoints": endpoints,
        "green": green,
        "green_definition": GREEN_DEFINITION,
        "mode": "spec-only" if config["endpoints"].get("spec_only") else "live",
        "analyzer_exit_code": completed.returncode,
    }
    block["adr_results"] = season1_adr_results(report)
    return block


def endpoint_exit_code(block: Mapping[str, Any]) -> int:
    score, minimum = block.get("score"), block.get("min_score")
    if block.get("status") != "ok" or score is None or minimum is None:
        return 0
    return 1 if score["total"] < minimum else 0


def describe(block: Mapping[str, Any]) -> str:
    score = block.get("score") or {}
    text = f"season-1 score {score.get('total')}/{score.get('max')} (grade {block.get('grade')}, spectral {block.get('spectral')})"
    if block.get("min_score") is not None:
        text += f", min_score {block['min_score']}: " + ("green" if block.get("green") else "not green")
    return text


def summarise_for_report(block: Mapping[str, Any]) -> dict[str, Any]:
    """The ``endpoints`` block as stored in the journeys report (ADR results move to ``adr``)."""

    return {key: value for key, value in block.items() if key != "adr_results"}


def stage_files(run_dir: Path) -> Sequence[Path]:
    return [run_dir / "endpoints" / "latest-report.json", run_dir / "endpoints" / "index.html"]
