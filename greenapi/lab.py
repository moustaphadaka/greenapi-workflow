"""The Hands-on Lab kit (P13-T01): ``greenapi doctor --lab`` and ``greenapi lab check STEP``.

``greenapi doctor --lab`` is checkpoint 0 ("Script de vérification au vert"):
on top of the generic checks it looks for the imported offline bundle, the
Lab repository and its ``lab/step-N`` solution branches, and a way to build
or run the orchestrator offline, then prints "Environnement prêt".

``greenapi lab check N`` verifies the expected state of step N from the run
history (``index.json`` and the run folders), never from a live service, so
it works without network. Fallback runs never validate a checkpoint.

Checkpoints, as written in the CFP's Lab outline:
1 Premier rapport de parcours généré; 2 Liste des signaux annotée;
3 Écart simulé affiché; 4 Budget respecté en local; 5 Pipeline qui échoue,
puis passe (two local ``ci``-profile runs: exit 3, then exit 0);
6 Signal de polling disparu.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from greenapi.doctor import DEFAULT_REGISTRY, CheckRegistry, CheckResult, DoctorContext

READY = "Environnement prêt / Environment ready"
STEPS = {
    0: "Script de vérification au vert",
    1: "Premier rapport de parcours généré",
    2: "Liste des signaux annotée",
    3: "Écart simulé affiché",
    4: "Budget respecté en local",
    5: "Pipeline qui échoue, puis passe",
    6: "Signal de polling disparu",
}
SIGNALS_FILE = "signals.md"
EXIT_NOT_REACHED = 5  # the run history lacks the state the step expects (invalid input for the check)


# -- run history ---------------------------------------------------------------------------------
@dataclass
class HistoryRun:
    id: str
    folder: Path
    manifest: Mapping[str, Any]
    report: Mapping[str, Any]

    @property
    def profile(self) -> str:
        return str((self.manifest.get("run") or {}).get("profile") or "")

    @property
    def exit_code(self) -> int | None:
        value = self.manifest.get("exit_code")
        return int(value) if isinstance(value, int) else None

    def stage_ok(self, name: str) -> bool:
        return ((self.manifest.get("stages") or {}).get(name) or {}).get("status") == "ok"

    @property
    def journeys(self) -> list[Mapping[str, Any]]:
        return [journey for journey in self.report.get("journeys") or [] if isinstance(journey, Mapping)]

    def signal_kinds(self) -> set[str]:
        return {str(signal.get("kind")) for journey in self.journeys for signal in journey.get("signals") or []}


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load_history(reports_root: Path) -> list[HistoryRun]:
    """Runs of the history in order, without fallback runs and unreadable folders."""

    root = Path(reports_root).expanduser().resolve()
    index = _read(root / "index.json")
    runs = []
    for item in (index or {}).get("runs") or []:
        if not isinstance(item, Mapping):
            continue
        folder = root / "runs" / str(item.get("id"))
        manifest = _read(folder / "run.json")
        report = _read(folder / "journeys-report.json")
        if not isinstance(manifest, Mapping) or not isinstance(report, Mapping) or manifest.get("fallback"):
            continue
        runs.append(HistoryRun(str(item.get("id")), folder, manifest, report))
    return runs


def _analysed(runs: Sequence[HistoryRun]) -> list[HistoryRun]:
    return [run for run in runs if run.stage_ok("analyze") and any(j.get("status") == "completed" for j in run.journeys)]


# -- checkpoints -----------------------------------------------------------------------------------
@dataclass
class LabContext:
    reports_root: Path
    signals_file: Path | None = None
    search: Sequence[Path] = ()
    doctor: Callable[[], list[CheckResult]] | None = None
    labels: Mapping[str, Sequence[str]] = field(default_factory=dict)


def _result(step: int, status: str, message: str, fix: str | None = None) -> CheckResult:
    return CheckResult(f"step {step}: {STEPS[step]}", status, message, fix, exit_code=EXIT_NOT_REACHED)


def check_step_1(context: LabContext) -> CheckResult:
    runs = _analysed(load_history(context.reports_root))
    if not runs:
        return _result(1, "fail", f"no analysed journey in {context.reports_root}",
                       "Run 'greenapi run' (or 'greenapi demo --cut lab') on the starting orchestrator.")
    run = runs[0]
    journey = next(j for j in run.journeys if j.get("status") == "completed")
    metrics = journey.get("metrics") or {}
    return _result(1, "pass", f"run {run.id}, journey {journey.get('id')}: {metrics.get('external_calls')} external and "
                              f"{metrics.get('internal_calls')} internal calls, {len(journey.get('signals') or [])} signals")


def signal_labels() -> dict[str, list[str]]:
    from greenapi.i18n import PAIRS

    labels: dict[str, list[str]] = {}
    for key, pair in PAIRS.items():
        if key.startswith("signal.kind."):
            labels[key.removeprefix("signal.kind.")] = [str(text) for text in pair]
    return labels


def _annotation_problems(text: str, run: HistoryRun, labels: Mapping[str, Sequence[str]]) -> list[str]:
    lines = [line.casefold() for line in text.splitlines()]
    problems = []
    for journey in run.journeys:
        for signal in journey.get("signals") or []:
            kind = str(signal.get("kind"))
            names = [kind, kind.replace("_", " "), *labels.get(kind, ())]
            rules = [str(anchor.get("rule")) for anchor in signal.get("anchors") or [] if anchor.get("rule")]
            accepted = [rule.casefold() for rule in rules]
            if signal.get("extension") or not rules:
                accepted += ["analyzer extension", "extension"]
            mentioned = [line for line in lines if any(name.casefold() in line for name in names)]
            if not mentioned:
                problems.append(f"{kind} is not listed")
            elif not any(any(rule in line for rule in accepted) for line in mentioned):
                expected = " or ".join(rules) if rules else "analyzer extension"
                problems.append(f"{kind} names no rule (expected {expected})")
    return sorted(set(problems))


def check_step_2(context: LabContext) -> CheckResult:
    runs = _analysed(load_history(context.reports_root))
    if not runs:
        return _result(2, "fail", "no analysed journey yet", "Complete step 1 first: greenapi lab check 1.")
    candidates = [context.signals_file] if context.signals_file else [Path(folder) / SIGNALS_FILE for folder in context.search]
    found = next((path for path in candidates if path is not None and path.is_file()), None)
    if found is None:
        where = ", ".join(str(path) for path in candidates if path is not None)
        return _result(2, "fail", f"no annotated signal list ({where})",
                       f"Write {SIGNALS_FILE}: one line per signal of the dashboard, with its official rule (for example DE08) "
                       "or 'analyzer extension'.")
    run = runs[-1]
    problems = _annotation_problems(found.read_text(encoding="utf-8"), run, context.labels or signal_labels())
    if problems:
        return _result(2, "fail", f"{found.name}: " + "; ".join(problems),
                       "Each signal of the latest analysed run needs its kind and its rule on one line.")
    return _result(2, "pass", f"{found} annotates the {len(run.signal_kinds())} signal kinds of run {run.id}")


def check_step_3(context: LabContext) -> CheckResult:
    for run in reversed(load_history(context.reports_root)):
        if not run.stage_ok("simulate"):
            continue
        for journey in run.journeys:
            simulation = journey.get("simulation") or {}
            delta = simulation.get("delta") or {}
            if simulation.get("label") == "simulated on mocks" and (
                (delta.get("calls") or 0) < 0 or (delta.get("wire_bytes") or 0) < 0
            ):
                return _result(3, "pass", f"run {run.id}, journey {journey.get('id')}: {delta.get('calls')} calls, "
                                          f"{delta.get('wire_bytes')} wire bytes (simulated on mocks)")
    return _result(3, "fail", "no simulated delta in the history",
                   "Run 'greenapi simulate' (or 'greenapi run') once the journey is analysed.")


def check_step_4(context: LabContext) -> CheckResult:
    runs = _analysed(load_history(context.reports_root))
    for run in reversed(runs):
        for journey in run.journeys:
            if (journey.get("budget") or {}).get("status") == "passed":
                return _result(4, "pass", f"run {run.id}: the budget of journey {journey.get('id')} is respected")
    latest = runs[-1] if runs else None
    detail = ""
    if latest is not None:
        failing = [str(rule.get("rule")) for journey in latest.journeys
                   for rule in (journey.get("budget") or {}).get("rules") or [] if rule.get("status") == "failed"]
        detail = f" (latest run {latest.id} fails: {', '.join(failing) or 'budget'})"
    return _result(4, "fail", "no run respects the journey budget yet" + detail,
                   "Fix the orchestrator (or set QUOTE_VARIANT=optimise), then run 'greenapi run' again.")


def check_step_5(context: LabContext) -> CheckResult:
    runs = [run for run in load_history(context.reports_root) if run.profile == "ci"]
    failing = next((position for position, run in enumerate(runs) if run.exit_code == 3), None)
    passing = None if failing is None else next(
        (run for run in runs[failing + 1:] if run.exit_code == 0), None)
    if failing is not None and passing is not None:
        return _result(5, "pass", f"ci runs {runs[failing].id} (exit 3) then {passing.id} (exit 0)")
    seen = ", ".join(f"{run.id} (exit {run.exit_code})" for run in runs) or "none"
    return _result(5, "fail", f"expected a ci-profile run with exit 3, then one with exit 0; ci runs: {seen}",
                   "Run 'greenapi --profile ci --set safety.allow_writes=true run' on the starting code, "
                   "then on the fix (the journey creates a quote, so the ci profile needs the write opt-in).")


def check_step_6(context: LabContext) -> CheckResult:
    runs = _analysed(load_history(context.reports_root))
    if not runs:
        return _result(6, "fail", "no analysed journey yet", "Complete the earlier steps first.")
    latest = runs[-1]
    earlier = [run for run in runs[:-1] if "polling" in run.signal_kinds()]
    if "polling" in latest.signal_kinds():
        return _result(6, "fail", f"run {latest.id} still shows the polling signal",
                       "Read /devis/{id}/evenements (text/event-stream) instead of polling /statut, then run again.")
    if not earlier:
        return _result(6, "fail", "no earlier run shows the polling signal to compare with",
                       "Measure the starting version first (step 1).")
    return _result(6, "pass", f"polling seen in run {earlier[-1].id}, gone in run {latest.id}")


def check_step_0(context: LabContext) -> CheckResult:
    results = context.doctor() if context.doctor else []
    failed = [result for result in results if result.status == "fail"]
    if failed:
        names = ", ".join(result.name for result in failed)
        result = _result(0, "fail", f"failed checks: {names}", "Run 'greenapi doctor --lab' and follow each fix.")
        result.exit_code = 6
        return result
    return _result(0, "pass", READY)


CHECKPOINTS: dict[int, Callable[[LabContext], CheckResult]] = {
    0: check_step_0, 1: check_step_1, 2: check_step_2, 3: check_step_3, 4: check_step_4, 5: check_step_5, 6: check_step_6,
}


def check(step: str | int, context: LabContext) -> CheckResult:
    from greenapi.errors import InputError

    try:
        number = int(str(step).removeprefix("step-").removeprefix("step"))
    except ValueError:
        number = -1
    if number not in CHECKPOINTS:
        raise InputError(f"Unknown Lab step {step!r}.", fix="Use a step from 0 to 6, for example: greenapi lab check 1.")
    return CHECKPOINTS[number](context)


# -- doctor --lab ----------------------------------------------------------------------------------
def _git(arguments: Sequence[str], cwd: Path, runner: Callable[..., subprocess.CompletedProcess]) -> str | None:
    try:
        result = runner(["git", *arguments], cwd=str(cwd), capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout if result.returncode == 0 else None


def lab_root() -> Path:
    from greenapi.season1 import season1_root

    return season1_root()


def check_offline_bundle(context: DoctorContext) -> CheckResult:
    state = context.artefacts().state()
    bundle = state.get("bundle")
    if isinstance(bundle, Mapping):
        return CheckResult("offline bundle", "pass", f"imported on {bundle.get('imported_at')} "
                                                     f"({len(bundle.get('images') or [])} images, files: {', '.join(bundle.get('files') or []) or 'none'})")
    if state.get("images") and context.artefacts().agent_path.is_file():
        return CheckResult("offline bundle", "pass", "images and the Java agent are cached (greenapi prefetch)")
    return CheckResult(
        "offline bundle", "warn", "no offline bundle imported and nothing prefetched",
        "Import the USB bundle (greenapi prefetch --import greenapi-bundle.tar), or run greenapi prefetch with network.",
    )


def check_lab_repository(context: DoctorContext) -> CheckResult:
    if not context.which("git"):
        return CheckResult("lab repository", "warn", "git is not installed",
                           "Install Git: the solution branches lab/step-N let you catch up a step.")
    root = lab_root()
    top = _git(["rev-parse", "--show-toplevel"], root, context.runner)
    if top is None:
        return CheckResult("lab repository", "warn", f"{root} is not a Git clone",
                           "Clone the Lab repository, or the git bundle of the USB key (git clone greenapi-lab.bundle).")
    refs = _git(["for-each-ref", "--format=%(refname:short)", "refs/heads/lab/", "refs/remotes/"], root, context.runner) or ""
    steps = sorted({int(match.group(1)) for match in re.finditer(r"(?:^|/)lab/step-(\d+)\s*$", refs, flags=re.MULTILINE)})
    missing = [step for step in range(1, 7) if step not in steps]
    if missing:
        return CheckResult("lab repository", "warn",
                           f"solution branches missing: {', '.join(f'lab/step-{step}' for step in missing)}",
                           "git fetch origin 'refs/heads/lab/*:refs/remotes/origin/lab/*' (or clone the git bundle again).")
    return CheckResult("lab repository", "pass", "solution branches lab/step-1 to lab/step-6 present")


def spring_boot_version(pom: Path) -> str | None:
    try:
        text = pom.read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r"<parent>.*?<version>([^<]+)</version>.*?</parent>", text, flags=re.DOTALL)
    return match.group(1).strip() if match else None


def demo_image(version: str) -> str:
    return f"greenapi/journey-demo:{version}"


def check_orchestrator_build(context: DoctorContext) -> CheckResult:
    from greenapi import __version__
    from greenapi.demo import orchestrator_jar

    demo = lab_root() / "samples" / "journey-demo"
    if orchestrator_jar(demo).is_file() and context.which("java"):
        return CheckResult("orchestrator build", "pass", "orchestrator built (orchestrator/target/quote-orchestrator.jar)")
    version = spring_boot_version(demo / "orchestrator" / "pom.xml")
    home = Path(context.environ.get("HOME") or context.environ.get("USERPROFILE") or Path.home())
    repository = home / ".m2" / "repository" / "org" / "springframework" / "boot" / "spring-boot-starter-parent" / str(version)
    if context.which("java") and context.which("mvn") and version and repository.is_dir():
        return CheckResult("orchestrator build", "pass", f"JDK and Maven with Spring Boot {version} in the local Maven repository")
    runtime = context.container_runtime()
    if runtime is not None and runtime.image_id(demo_image(__version__)):
        return CheckResult("orchestrator build", "pass", f"demo image {demo_image(__version__)} present")
    return CheckResult(
        "orchestrator build", "warn",
        "no built orchestrator, no offline Maven repository and no demo image",
        "With network: mvn -f samples/journey-demo/orchestrator/pom.xml dependency:go-offline package; "
        "without: import the USB bundle. Meanwhile 'greenapi demo --twin' plays the same journey on the Python twin.",
    )


def register_lab_checks(registry: CheckRegistry) -> None:
    registry.register("offline bundle", check_offline_bundle, lab_only=True)
    registry.register("lab repository", check_lab_repository, lab_only=True)
    registry.register("orchestrator build", check_orchestrator_build, lab_only=True)


LAB_CHECKS = ("offline bundle", "lab repository", "orchestrator build")
if not any(name in LAB_CHECKS for name in DEFAULT_REGISTRY.names()):
    register_lab_checks(DEFAULT_REGISTRY)
