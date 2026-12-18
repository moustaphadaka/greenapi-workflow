"""``greenapi demo``: the talks' timed cuts, resume points and fallback reports (P11-T03).

A cut is a list of runs of the bundled demo; each run is a list of segments,
and greenapi pauses after each segment for the speaker, services still
running. ``--cut conf`` and ``--cut tia`` follow the CFP outlines (record,
mock and model, replay and analyse, simulate, gate), then run the fixed
version so the gate fails and then passes; ``--cut lab`` follows the Lab's
steps and checkpoints (3 h, or 2 h without step 6). The season-1 result is
only the "endpoints" panel of the dashboard (PRM-33).

``--from STAGE`` continues the latest demo run at STAGE after a failure.
``--fallback`` copies pre-generated runs (``samples/journey-demo/fallback``)
into the history with ``fallback: true``, so the dashboard banner says
"rapport pré-généré"; ``--make-fallback`` produces them from pinned inputs.
"""

from __future__ import annotations

import json
import shutil
import sys
import time
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence, TextIO
from urllib.parse import urlsplit

from greenapi.config import LoadedConfig, load_config
from greenapi.errors import EXIT_INTERRUPTED, InputError
from greenapi.pipeline import STAGE_ORDER

FALLBACK_SCHEMA = "greenapi.fallback/v1"
RESTITUTION_FILES = ("run.json", "journeys-report.json", "summary.md", "dashboard.html")
RESTITUTION_DIRS = ("arazzo", "plans", "endpoints")


@dataclass(frozen=True)
class Segment:
    """A time slot of a cut: the greenapi stages it plays (none for a slide or a reading step)."""

    title: str
    stages: tuple[str, ...]
    minutes: float
    show: str
    expect: str
    checkpoint: str | None = None
    minutes_2h: float | None = None  # the Lab's 2-hour variant: None keeps ``minutes``, 0 drops the slot
    check_step: int | None = None  # ``greenapi lab check N`` verifies the checkpoint

    def duration(self, lab_duration: str = "3h") -> float:
        if lab_duration == "2h" and self.minutes_2h is not None:
            return self.minutes_2h
        return self.minutes


@dataclass(frozen=True)
class DemoRun:
    label: str
    title: str
    segments: tuple[Segment, ...]
    variant: str = "baseline"
    events: bool = False
    expect_exit: int = 3
    lab_minimum: str = "2h"  # "3h": only in the 3-hour Lab

    @property
    def stages(self) -> tuple[str, ...]:
        names = {name for segment in self.segments for name in segment.stages}
        return tuple(name for name in STAGE_ORDER if name in names)


@dataclass(frozen=True)
class Cut:
    name: str
    title: str
    minutes: int
    runs: tuple[DemoRun, ...]
    opening: tuple[Segment, ...] = ()
    closing: tuple[Segment, ...] = ()
    minutes_2h: int | None = None


ALL_STAGES = tuple(STAGE_ORDER)
NO_COMMAND = "pas de commande"


def _fixed_run(minutes: float) -> DemoRun:
    return DemoRun(
        label="corrige",
        title="Version corrigée (le commit qui passe)",
        variant="optimise",
        events=True,
        expect_exit=0,
        segments=(
            Segment("La version corrigée passe le contrôle", ALL_STAGES, minutes,
                    "le même parcours sur la variante optimisée (lots, fields, cache, gzip, appels parallèles, flux d'événements)",
                    "verdict passed (exit 0) : budget respecté, plus de N+1 ni de polling"),
        ),
    )


def _talk_runs(minutes: Sequence[float]) -> tuple[DemoRun, ...]:
    record, mock_model, replay_analyze, simulate, gate, fixed = minutes
    baseline = DemoRun(
        label="depart",
        title="Point de départ (la pull request qui échoue)",
        segments=(
            Segment("Enregistrer", ("endpoints", "record"), record,
                    "l'orchestrateur lancé avec les URL de ses dépendances redirigées et l'agent OpenTelemetry ; un parcours joué ; panneau « endpoints verts » de la saison 1",
                    "record ok : appels externes et internes comptés, tailles, champs lus, valeurs hachées"),
            Segment("Mocker et modéliser", ("mock", "model"), mock_model,
                    "les contrats importés dans Microcks ; le YAML Arazzo généré et ses expressions d'exécution",
                    "mock ok (Microcks de la run) ; model ok : 3 étapes, liens entre étapes"),
            Segment("Rejouer et analyser", ("replay", "analyze"), replay_analyze,
                    "le rejeu (un traceparent par étape), l'arbre d'appels, les signaux et leurs règles officielles",
                    "signaux : N+1, appel en double, over-fetching, polling, échanges non compressés ou non mis en cache"),
            Segment("Simuler", ("simulate",), simulate,
                    "la version optimisée du contrat servie par Microcks, le rejeu du plan optimisé, l'écart avant/après",
                    "écart simulé sur mocks (étiqueté « simulated on mocks »), budget projeté"),
            Segment("Bloquer en CI", ("gate",), gate,
                    "le budget du parcours et l'ADR journey_budget : la pull request de départ échoue",
                    "verdict failed (exit 3) : budget dépassé, N+1 interdit"),
        ),
    )
    return baseline, _fixed_run(fixed)


CUTS: dict[str, Cut] = {
    # Conférence: CFP "Déroulé (45 min)"; the gate slot (36-40 min) shows the failing then the passing run.
    "conf": Cut(
        "conf", "Conférence (45 min)", 45, _talk_runs((7, 7, 10, 7, 2, 2)),
        opening=(Segment("Le problème", (), 5,
                         "rappel de 2026 en une diapositive ; un parcours dont tous les endpoints sont verts mais qui gaspille ; le parcours complété comme unité de mesure",
                         NO_COMMAND),),
        closing=(Segment("Limites, perspectives et questions", (), 5,
                         "passer des octets à l'énergie reste une approximation ; ce qui manque au référentiel (N+1, batching, parallélisation) ; perspective Microcks 2.0 (en cours de développement)",
                         NO_COMMAND),),
    ),
    # Tools-in-Action: CFP "Déroulé (30 min)".
    "tia": Cut(
        "tia", "Tools-in-Action (30 min)", 30, _talk_runs((5, 4, 7, 5, 1.5, 1.5)),
        opening=(Segment("Contexte", (), 3,
                         "de la saison 1 (l'endpoint) à la saison 2 (le parcours) ; la commande unique", NO_COMMAND),),
        closing=(Segment("Questions", (), 3, "liens et ressources", NO_COMMAND),),
    ),
    # Hands-on Lab: CFP "Déroulé (3 h, variante de 2 h)"; the 2 h variant drops the break and step 6.
    "lab": Cut(
        "lab", "Hands-on Lab (3 h, variante 2 h)", 180, minutes_2h=110,
        opening=(Segment("Accueil, objectifs, vérification de l'environnement", (), 15,
                         "greenapi doctor --lab sur chaque poste", "« Environnement prêt »",
                         checkpoint="Script de vérification au vert", minutes_2h=10, check_step=0),),
        runs=(
            DemoRun(
                label="depart",
                title="Étapes 1 à 3 : mesurer, lire, simuler",
                segments=(
                    Segment("1. Mesurer le point de départ du parcours (enregistrer, rejouer)",
                            ("endpoints", "record", "mock", "model", "replay", "analyze"), 25,
                            "greenapi run sur l'orchestrateur de départ", "premier rapport de parcours",
                            checkpoint="Premier rapport de parcours généré", minutes_2h=20, check_step=1),
                    Segment("2. Lire l'arbre d'appels et les signaux, les rattacher aux règles", (), 25,
                            "le dashboard : arbre d'appels, signaux, règles officielles ou « analyzer extension »",
                            "chaque signal rattaché à sa règle (signals.md)", checkpoint="Liste des signaux annotée",
                            minutes_2h=15, check_step=2),
                    Segment("Pause", (), 10, "—", NO_COMMAND, minutes_2h=0),
                    Segment("3. Simuler la correction sur Microcks (contrat optimisé, rejeu)", ("simulate", "gate"), 30,
                            "le contrat optimisé dans Microcks, le rejeu, l'écart avant/après",
                            "écart simulé affiché ; le budget échoue encore sur le code de départ",
                            checkpoint="Écart simulé affiché", minutes_2h=20, check_step=3),
                ),
            ),
            DemoRun(
                label="corrige",
                title="Étapes 4 et 5 : corriger, mesurer, verrouiller",
                variant="optimise",
                expect_exit=0,
                segments=(
                    Segment("4. Corriger l'orchestrateur, mesurer à nouveau, comparer à la simulation",
                            ("endpoints", "record", "mock", "model", "replay", "analyze", "simulate"), 35,
                            "la variante corrigée de l'orchestrateur, comparée à la simulation (greenapi compare)",
                            "le mesuré rejoint le simulé", checkpoint="Budget respecté en local", minutes_2h=30, check_step=4),
                    Segment("5. Verrouiller avec un budget de parcours en CI et un ADR", ("gate",), 15,
                            "le profil ci en local : la version de départ échoue (exit 3), la corrigée passe (exit 0)",
                            "verdict passed (exit 0)", checkpoint="Pipeline qui échoue, puis passe", minutes_2h=10, check_step=5),
                ),
            ),
            DemoRun(
                label="evenements",
                title="Étape 6 : remplacer le polling par un événement",
                variant="optimise",
                events=True,
                expect_exit=0,
                lab_minimum="3h",
                segments=(
                    Segment("6. Remplacer le polling par un événement, ou brancher votre propre API", ALL_STAGES, 20,
                            "le client qui lit /devis/{id}/evenements (text/event-stream) au lieu d'interroger /statut",
                            "le signal de polling a disparu", checkpoint="Signal de polling disparu", check_step=6),
                ),
            ),
        ),
        closing=(Segment("Conclusion et ressources", (), 5, "liens, branches de solution, brancher sa propre API", NO_COMMAND),),
    ),
}


def quoted(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


@dataclass
class DemoSettings:
    config_path: Path
    profile: str = "demo"
    set_values: Sequence[str] = ()
    lang: str | None = None
    twin: bool | None = None  # None: the Spring Boot jar when built and a JDK is present, else the twin
    environment: Mapping[str, str] | None = None


def orchestrator_jar(base: Path) -> Path:
    return base / "orchestrator" / "target" / "quote-orchestrator.jar"


def use_twin(settings: DemoSettings, base: Path, which: Callable[[str], str | None] = shutil.which) -> bool:
    if settings.twin is not None:
        return settings.twin
    return not (which("java") and orchestrator_jar(base).is_file())


def run_overrides(run: DemoRun, settings: DemoSettings, base: Path, target_url: str) -> list[str]:
    python = f'"{sys.executable}"'
    record = f"{python} play_journey.py" + (" --events" if run.events else "")
    port = urlsplit(target_url).port or 8095
    overrides = [
        f"record.command={quoted(record)}",
        f"target.start.env.QUOTE_VARIANT={run.variant}",
        f"target.start.env.SERVER_PORT={quoted(str(port))}",
    ]
    if use_twin(settings, base):
        overrides += [
            "target.start.command=" + quoted(f"{python} twin/quote_twin.py --port {port}"),
            "target.java_agent=false",
        ]
    return overrides


def load_run_config(settings: DemoSettings, run: DemoRun) -> LoadedConfig:
    flags = {"report": {"lang": settings.lang}} if settings.lang else None
    first = load_config(settings.config_path, profile=settings.profile, set_values=list(settings.set_values),
                        flags=flags, environment=settings.environment)
    overrides = run_overrides(run, settings, settings.config_path.parent, str(first.values["target"]["url"]))
    return load_config(settings.config_path, profile=settings.profile, set_values=[*overrides, *settings.set_values],
                       flags=flags, environment=settings.environment)


def window(start: float, end: float) -> str:
    return f"{start:g}–{end:g} min"


def cue_lines(segment: Segment, start: float, end: float) -> list[str]:
    lines = [f"── {window(start, end)} · {segment.title} ──", f"   Montrer : {segment.show}", f"   Attendu : {segment.expect}"]
    if segment.checkpoint:
        check = f" (greenapi lab check {segment.check_step})" if segment.check_step else ""
        check = " (greenapi doctor --lab)" if segment.check_step == 0 else check
        lines.append(f"   Point de contrôle : {segment.checkpoint}{check}")
    return lines


def runs_for(cut: Cut, lab_duration: str = "3h") -> list[DemoRun]:
    """The cut's runs for a Lab variant, without the slots the variant drops."""

    runs = []
    for run in cut.runs:
        if run.lab_minimum == "3h" and lab_duration == "2h":
            continue
        segments = tuple(segment for segment in run.segments if segment.stages or segment.duration(lab_duration) > 0)
        runs.append(replace(run, segments=segments))
    return runs


def timeline(cut: Cut, lab_duration: str = "3h") -> list[tuple[float, float, Segment, DemoRun | None]]:
    """Every slot of the cut with its start and end minute."""

    slots: list[tuple[Segment, DemoRun | None]] = [(segment, None) for segment in cut.opening]
    for run in runs_for(cut, lab_duration):
        slots.extend((segment, run) for segment in run.segments)
    slots.extend((segment, None) for segment in cut.closing)
    rows = []
    clock = 0.0
    for segment, run in slots:
        duration = segment.duration(lab_duration)
        if duration <= 0 and not segment.stages:
            continue
        rows.append((clock, clock + duration, segment, run))
        clock += duration
    return rows


def play(
    cut_name: str,
    settings: DemoSettings,
    *,
    from_stage: str | None = None,
    lab_duration: str = "3h",
    interactive: bool = True,
    hooks: Any = None,
    run_root: Path | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    prompt: Callable[[str], str] = input,
    preflight: bool = True,
) -> int:
    """Play a cut; returns 0 when every run ended as the cut expects, else the first unexpected exit code."""

    from greenapi.orchestrator import RunOptions, execute
    from greenapi.run_store import latest_run

    out = stdout or sys.stdout
    err = stderr or sys.stderr
    cut = CUTS[cut_name]
    runs = runs_for(cut, lab_duration)
    base = settings.config_path.parent
    if from_stage is not None and from_stage not in STAGE_ORDER:
        raise InputError(f"Unknown stage {from_stage!r} for --from.", fix=f"Choose one of {', '.join(STAGE_ORDER)}.")

    def say(*lines: str) -> None:
        for line in lines:
            print(line, file=out, flush=True)

    clock = sum(segment.duration(lab_duration) for segment in cut.opening)
    windows: dict[tuple[int, int], tuple[float, float]] = {}
    for position, run in enumerate(runs):
        for number, segment in enumerate(run.segments):
            windows[(position, number)] = (clock, clock + segment.duration(lab_duration))
            clock += segment.duration(lab_duration)

    twin = use_twin(settings, base)
    target = "jumeau Python (twin/quote_twin.py)" if twin else "orchestrateur Spring Boot (orchestrator/)"
    variant = f", variante {lab_duration}" if cut_name == "lab" else ""
    say(f"greenapi demo — {cut.title}{variant} — cible : {target}")
    if twin and settings.twin is None:
        say("  (orchestrator/target/quote-orchestrator.jar absent ou pas de JDK : le jumeau Python joue le même parcours)")
    start = 0
    resume_dir: Path | None = None
    if from_stage is not None:
        root = run_root or Path(load_run_config(settings, runs[0]).values["report"]["dir"])
        resume_dir = latest_run(root)
        if resume_dir is None:
            raise InputError(f"No earlier demo run in {root} to continue at {from_stage}.",
                             fix="Start the cut from the beginning, or use --fallback.")
        start = resumed_position(runs, resume_dir)
        say(f"Reprise de {resume_dir.name} ({runs[start].label}) à l'étape {from_stage}")
    else:
        elapsed = 0.0
        for segment in cut.opening:
            duration = segment.duration(lab_duration)
            say(*cue_lines(segment, elapsed, elapsed + duration))
            elapsed += duration
            _pause(interactive, prompt, out)

    for position in range(start, len(runs)):
        run = runs[position]
        config = load_run_config(settings, run)
        stages = run.stages
        resume = resume_dir if position == start else None
        if resume is not None:
            stages = tuple(name for name in stages if STAGE_ORDER.index(name) >= STAGE_ORDER.index(str(from_stage)))
        if not stages:
            continue
        boundaries = _segment_ends(run, stages)
        say("", f"▶ {run.title}")
        first_open = next(number for number, segment in enumerate(run.segments) if any(name in stages for name in segment.stages))
        printed: set[int] = set(range(first_open))  # slots done before --from

        def announce(number: int, run: DemoRun = run, position: int = position, printed: set[int] = printed) -> None:
            if number in printed:
                return
            printed.add(number)
            say(*cue_lines(run.segments[number], *windows[(position, number)]))

        announce(first_open)

        def after_stage(name: str, result: Any, run: DemoRun = run, boundaries: dict[str, int] = boundaries,
                        announce: Callable[[int], None] = announce) -> None:
            if name not in boundaries or getattr(result, "status", "ok") == "failed":
                return
            following = range(boundaries[name] + 1, len(run.segments))
            if not following:
                return
            _pause(interactive, prompt, out)  # end of a slot: the speaker comments, services still running
            for number in following:
                announce(number)
                if run.segments[number].stages:
                    return
                _pause(interactive, prompt, out)  # a slide, a reading step or the break

        options = RunOptions(
            only=list(stages),
            resume=resume,
            run_root=run_root,
            interactive=interactive,
            open_report=False,
            after_stage=after_stage,
            preflight=preflight and position == start,
        )
        code = execute(config, options, hooks=hooks, stdout=out, stderr=err)
        if code == EXIT_INTERRUPTED:
            return code
        if code != run.expect_exit:
            print(f"Run {run.label}: exit {code}, the cut expects {run.expect_exit}: "
                  f"continue with 'greenapi demo --cut {cut_name} --from STAGE' or 'greenapi demo --cut {cut_name} --fallback'.",
                  file=err, flush=True)
            return code or 1
        say(f"✔ {run.title} : exit {code} comme prévu")
        if position + 1 < len(runs):
            _pause(interactive, prompt, out)
            time.sleep(1.0)  # run ids have a one-second resolution
    for segment in cut.closing:
        duration = segment.duration(lab_duration)
        say(*cue_lines(segment, clock, clock + duration))
        clock += duration
    say("Fin de la démo.")
    return 0


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def cue_sheet(cut_name: str) -> str:
    """The cut's cue sheet (Markdown): commands, expected outputs and timings (P11-T03)."""

    cut = CUTS[cut_name]
    lab = cut_name == "lab"
    command = f"greenapi demo --cut {cut_name}"
    lines = [
        f"# Fiche de conduite — {cut.title}",
        "",
        f"<!-- Generated by `greenapi demo --cut {cut_name} --cue-sheet` from greenapi/demo.py; do not edit by hand. -->",
        "",
        "| Commande | Usage |",
        "|---|---|",
        f"| `{command}`{' (`--lab-duration 2h` pour la variante de 2 h)' if lab else ''} | joue la coupe ; pause après chaque créneau (Entrée pour continuer), services toujours lancés |",
        f"| `{command} --from STAGE` | reprend la dernière run de la démo à l'étape STAGE après un incident |",
        f"| `{command} --fallback` | Plan B : copie les runs pré-générées dans l'historique, signalées « rapport pré-généré » à l'écran |",
        f"| `{command} --make-fallback` | la veille : produit les runs pré-générées (`samples/journey-demo/fallback/{cut_name}/`) |",
        "| `greenapi doctor` | avant de monter sur scène : environnement prêt |",
        "",
        "Runs jouées :",
        "",
    ]
    for run in runs_for(cut, "3h"):
        client = "client avec flux d'événements" if run.events else "client qui interroge /statut"
        extra = " (3 h seulement)" if run.lab_minimum == "3h" else ""
        lines.append(f"* `{run.label}` — {run.title} : variante `{run.variant}`, {client}, exit attendu {run.expect_exit}{extra}.")
    lines.append("")
    durations = ("3h", "2h") if lab else ("3h",)
    rows = {duration: {id(segment): (start, end) for start, end, segment, _ in timeline(cut, duration)} for duration in durations}
    header = "| 3 h | 2 h | Créneau | Étapes greenapi | Reprise | Montrer | Attendu | Point de contrôle |" if lab else \
        "| Temps | Créneau | Étapes greenapi | Reprise | Montrer | Attendu |"
    lines += [header, "|" + "---|" * header.count(" | ") + "---|"]
    for start, end, segment, run in timeline(cut, "3h"):
        stages = ", ".join(segment.stages) if segment.stages else "—"
        resume = f"`--from {segment.stages[0]}`" if segment.stages else "—"
        cells = []
        for duration in durations:
            slot = rows[duration].get(id(segment))
            cells.append(window(*slot) if slot else "—")
        if lab:
            check = "—"
            if segment.checkpoint:
                command_text = "greenapi doctor --lab" if segment.check_step == 0 else f"greenapi lab check {segment.check_step}"
                check = f"{segment.checkpoint} (`{command_text}`)"
            cells += [segment.title, stages, resume, segment.show, segment.expect, check]
        else:
            cells += [segment.title, stages, resume, segment.show, segment.expect]
        lines.append("| " + " | ".join(_cell(cell) for cell in cells) + " |")
    total = f"{cut.minutes} min" + (f" (variante 2 h : {cut.minutes_2h} min + {120 - cut.minutes_2h} min de marge)" if lab and cut.minutes_2h else "")
    lines += [
        "",
        f"Durée totale : {total}. Les étapes « Montrer » ne rejouent rien de la saison 1 : son résultat n'est que le panneau « endpoints » du dashboard (PRM-33).",
        "",
        "Si une étape échoue : la ligne `Fix:` de greenapi dit quoi faire ; reprendre avec la colonne « Reprise », ou passer au Plan B (`--fallback`).",
        "",
    ]
    return "\n".join(lines)


def resumed_position(runs: Sequence[DemoRun], run_dir: Path) -> int:
    """Which run of the cut an earlier run folder belongs to, from its variant and client."""

    try:
        manifest = json.loads((Path(run_dir) / "run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    config = manifest.get("config") or {}
    start = (config.get("target") or {}).get("start") or {}
    variant = (start.get("env") or {}).get("QUOTE_VARIANT")
    events = "--events" in str((config.get("record") or {}).get("command") or "")
    for position, run in enumerate(runs):
        if run.variant == variant and run.events == events:
            return position
    return 0


def _segment_ends(run: DemoRun, stages: Sequence[str]) -> dict[str, int]:
    """Last selected stage of each segment -> its index."""

    ends = {}
    for number, segment in enumerate(run.segments):
        chosen = [name for name in segment.stages if name in stages]
        if chosen:
            ends[chosen[-1]] = number
    return ends


def _pause(interactive: bool, prompt: Callable[[str], str], out: TextIO) -> None:
    if not interactive:
        return
    out.flush()
    prompt("   Entrée pour continuer (Ctrl+C pour arrêter) ")


# -- fallback runs -----------------------------------------------------------------------------
def fallback_root(base: Path) -> Path:
    return base / "fallback"


def make_fallback(
    cut_name: str,
    settings: DemoSettings,
    *,
    hooks: Any = None,
    lab_duration: str = "3h",
    now: datetime | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    preflight: bool = True,
) -> Path:
    """Run every run of a cut non-interactively and keep its restitution files (never raw recordings)."""

    import tempfile

    from greenapi.orchestrator import RunOptions, execute
    from greenapi.run_store import latest_run

    out = stdout or sys.stdout
    err = stderr or sys.stderr
    base = settings.config_path.parent
    target = fallback_root(base) / cut_name
    cut = CUTS[cut_name]
    entries = []
    with tempfile.TemporaryDirectory(prefix="greenapi-fallback-") as scratch:
        staging = Path(scratch) / cut_name
        staging.mkdir()
        for run in runs_for(cut, lab_duration):
            config = load_run_config(settings, run)
            root = Path(scratch) / f"reports-{run.label}"
            options = RunOptions(only=list(ALL_STAGES), run_root=root, interactive=False, open_report=False, preflight=preflight)
            code = execute(config, options, hooks=hooks, stdout=out, stderr=err)
            if code != run.expect_exit:
                raise InputError(f"Fallback run {cut_name}/{run.label} ended with exit {code}, expected {run.expect_exit}; nothing was written.")
            source = latest_run(root)
            assert source is not None
            destination = staging / run.label
            copy_restitution(source, destination)
            entries.append({"label": run.label, "title": run.title, "variant": run.variant, "events": run.events,
                            "exit_code": code, "source_run": source.name})
        from greenapi import __version__
        from greenapi.observers.containers import ArtefactCache
        from greenapi.prefetch import versions_lock_digest

        manifest = {
            "schema": FALLBACK_SCHEMA,
            "cut": cut_name,
            "tool": {"name": "greenapi", "version": __version__},
            "versions_lock_sha256": versions_lock_digest(ArtefactCache()),
            "created": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "target": "twin" if use_twin(settings, base) else "spring-boot",
            "inputs": "journeys/getQuote.inputs.yaml",
            "runs": entries,
        }
        (staging / "fallback.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        if target.exists():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(staging, target)
    print(f"Fallback runs written to {target}", file=out, flush=True)
    return target


def copy_restitution(source: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for name in RESTITUTION_FILES:
        if (source / name).is_file():
            shutil.copyfile(source / name, destination / name)
    for name in RESTITUTION_DIRS:
        folder = source / name
        if folder.is_dir():
            shutil.copytree(folder, destination / name, ignore=shutil.ignore_patterns("*.har", "*.log"))


def install_fallback(
    cut_name: str,
    base: Path,
    reports_root: Path,
    *,
    lang: str | None = None,
    now: datetime | None = None,
    extra_roots: Sequence[Path] = (),
) -> list[Path]:
    """Copy the pre-generated runs of a cut into the history, marked ``fallback: true``."""

    from greenapi.render import render_run

    candidates = [fallback_root(base) / cut_name, *(Path(root) / "fallback" / cut_name for root in extra_roots)]
    source = next((folder for folder in candidates if (folder / "fallback.json").is_file()), None)
    if source is None:
        raise InputError(
            f"No fallback runs for the {cut_name} cut.",
            fix=f"Run 'greenapi demo --cut {cut_name} --make-fallback' before the talk, or import the offline bundle.",
        )
    manifest = json.loads((source / "fallback.json").read_text(encoding="utf-8"))
    root = Path(reports_root).expanduser().resolve()
    (root / "runs").mkdir(parents=True, exist_ok=True)
    started = (now or datetime.now(timezone.utc)).replace(microsecond=0)
    installed = []
    for offset, entry in enumerate(manifest.get("runs") or []):
        folder = source / str(entry["label"])
        stamp = started + timedelta(seconds=offset)
        run_id = f"{stamp.strftime('%Y%m%d-%H%M%S')}-fallback"
        while (root / "runs" / run_id).exists():
            stamp += timedelta(seconds=1)
            run_id = f"{stamp.strftime('%Y%m%d-%H%M%S')}-fallback"
        destination = root / "runs" / run_id
        copy_restitution(folder, destination)
        _mark_fallback(destination, run_id)
        _add_to_index(root, destination, run_id)
        render_run(destination, lang=lang)
        installed.append(destination)
    if installed:
        (root / "latest.json").write_text(json.dumps({"run_id": installed[-1].name, "path": f"runs/{installed[-1].name}"}, indent=2) + "\n", encoding="utf-8")
    return installed


def _mark_fallback(destination: Path, run_id: str) -> None:
    manifest_path = destination / "run.json"
    report_path = destination / "journeys-report.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    manifest["fallback"] = True
    manifest["run"]["id"] = run_id
    report["run"]["fallback"] = True
    report["run"]["id"] = run_id
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _add_to_index(root: Path, destination: Path, run_id: str) -> None:
    from greenapi.run_store import _record_in_index

    index_path = root / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.is_file() else {"schema": "greenapi.run-index/v1", "runs": []}
    report = json.loads((destination / "journeys-report.json").read_text(encoding="utf-8"))
    run = report.get("run") or {}
    index.setdefault("runs", []).append({"id": run_id, "profile": run.get("profile"), "timestamp": run.get("timestamp")})
    index_path.write_text(json.dumps(index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    verdict = report.get("verdict") or {}
    _record_in_index(root, run_id, {
        "status": verdict.get("status"),
        "exit_code": verdict.get("exit_code"),
        "fallback": True,
        "partial": bool(run.get("partial")),
        "journeys": [{"id": journey.get("id"), "status": journey.get("status"),
                      "budget": (journey.get("budget") or {}).get("status")} for journey in report.get("journeys") or []],
    })
