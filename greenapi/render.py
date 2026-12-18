"""Renderers of a run folder (P09-T01): dashboard, summary and plugins.

A renderer is a ``renderer`` plugin with ``render(context) -> Path | None``.
The built-ins write ``dashboard.html`` and ``summary.md``; plugin renderers
receive the same :class:`RenderContext` and may write more files in the run
folder. ``greenapi report RUN_DIR`` renders again from the stored JSON.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, TextIO

from greenapi.dashboard import render_dashboard
from greenapi.errors import InputError
from greenapi.i18n import normalise_lang
from greenapi.plugins import Registry
from greenapi.summary import render_summary

MAX_ARAZZO_BYTES = 512 * 1024


@dataclass
class RenderContext:
    run_dir: Path
    report: Mapping[str, Any]
    manifest: Mapping[str, Any]
    lang: str = "fr"
    project: str | None = None
    arazzo_texts: Mapping[str, str] = field(default_factory=dict)


class DashboardRenderer:
    name = "dashboard"

    def render(self, context: RenderContext) -> Path:
        path = context.run_dir / "dashboard.html"
        document = render_dashboard(
            context.report,
            context.manifest,
            lang=context.lang,
            project=context.project,
            arazzo_texts=context.arazzo_texts,
        )
        path.write_text(document, encoding="utf-8")
        return path


class SummaryRenderer:
    name = "summary"

    def render(self, context: RenderContext) -> Path:
        path = context.run_dir / "summary.md"
        path.write_text(render_summary(context.report, context.manifest, lang=context.lang, project=context.project), encoding="utf-8")
        return path


BUILT_IN_RENDERERS = (DashboardRenderer, SummaryRenderer)


def register_renderers(registry: Registry) -> None:
    for renderer in BUILT_IN_RENDERERS:
        registry.register("renderer", renderer.name, renderer())


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise InputError(f"{path} does not exist.", fix="Pass a run folder written by greenapi run.") from error
    except (OSError, ValueError) as error:
        raise InputError(f"{path} cannot be read: {error}") from error


def _arazzo_texts(run_dir: Path, report: Mapping[str, Any]) -> dict[str, str]:
    texts = {}
    root = run_dir.resolve()
    for journey in report.get("journeys") or []:
        file_name = (journey.get("arazzo") or {}).get("file")
        if not file_name:
            continue
        path = (run_dir / str(file_name)).resolve()
        if root not in path.parents or not path.is_file() or path.stat().st_size > MAX_ARAZZO_BYTES:
            continue
        texts[str(journey["id"])] = path.read_text(encoding="utf-8", errors="replace")
    return texts


def load_context(run_dir: Path | str, lang: str | None = None) -> RenderContext:
    run_dir = Path(run_dir)
    if not run_dir.is_dir():
        raise InputError(f"{run_dir} is not a run folder.", fix="Pass a folder under reports/greenapi/runs/.")
    report = _read_json(run_dir / "journeys-report.json")
    manifest = _read_json(run_dir / "run.json") if (run_dir / "run.json").is_file() else {}
    config = manifest.get("config") or {}
    chosen = normalise_lang(lang or (config.get("report") or {}).get("lang"))
    project = (config.get("project") or {}).get("name")
    return RenderContext(run_dir, report, manifest, chosen, project, _arazzo_texts(run_dir, report))


def _renderers(registry: Registry | None) -> list[tuple[str, Any, str]]:
    if registry is None:
        return [(renderer.name, renderer(), "built-in") for renderer in BUILT_IN_RENDERERS]
    return [(record.name, record.plugin, record.origin) for record in registry.list() if record.kind == "renderer"]


def render_run(
    run_dir: Path | str,
    *,
    lang: str | None = None,
    registry: Registry | None = None,
    err: TextIO | None = None,
) -> Path | None:
    """Run every renderer on a run folder; returns the dashboard path."""

    context = load_context(run_dir, lang)
    dashboard: Path | None = None
    for name, renderer, origin in _renderers(registry):
        render = getattr(renderer, "render", None)
        if not callable(render):
            continue
        try:
            path = render(context)
        except Exception as error:  # noqa: BLE001 - one renderer must not hide the others
            if origin == "built-in":
                raise
            if err is not None:
                print(f"Renderer {name} ({origin}) failed: {error}", file=err)
            continue
        if name == "dashboard" and path:
            dashboard = Path(path)
    return dashboard
