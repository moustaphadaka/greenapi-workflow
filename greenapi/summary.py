"""Markdown summary of a run (P09-T01): ``summary.md`` next to the dashboard.

Same truth as the dashboard, in the configured language, short enough for a
CI job summary or a pull request comment: verdict, endpoints against journey,
per journey the metrics, the energy and CO2e range, signals with their
verbatim rule titles, the simulation (labelled) and the budget, then the
methodology and the attributions.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from greenapi.i18n import (
    PAIRS,
    format_number,
    format_signed,
    known_sentence,
    normalise_lang,
    recommendation_key,
    text,
)

ICONS = {"pass": "✔", "fail": "✖", "warn": "⚠", "skip": "–", "info": "ℹ"}
TONES = {
    "passed": "pass", "ok": "pass", "completed": "pass", "match": "pass", "green": "pass", "would_pass": "pass",
    "failed": "fail", "would_fail": "fail", "mismatch": "fail", "not_green": "fail",
    "partial": "warn", "advisory": "warn", "unreliable": "warn", "shared": "warn",
    "skipped": "skip", "not_run": "skip", "not_configured": "skip", "unavailable": "skip",
}
STAGES = ("endpoints", "record", "mock", "model", "replay", "analyze", "simulate", "gate")


def _cell(value: Any) -> str:
    return str("" if value is None else value).replace("|", "\\|").replace("\n", " ")


def _table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> list[str]:
    lines = ["| " + " | ".join(_cell(h) for h in headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    return lines


class _Writer:
    def __init__(self, lang: str) -> None:
        self.lang = lang

    def t(self, key: str, **params: Any) -> str:
        localised = {
            name: format_number(value, self.lang) if isinstance(value, (int, float)) and not isinstance(value, bool) else value
            for name, value in params.items()
        }
        return text(key, self.lang, **localised)

    def opt(self, key: str, fallback: Any) -> str:
        return self.t(key) if key in PAIRS else str(fallback)

    def n(self, value: Any, unit: str | None = None, digits: int | None = None) -> str:
        if value is None:
            return "—"
        shown = format_number(value, self.lang, digits)
        return f"{shown}\u00a0{self.t(unit)}" if unit else shown

    def s(self, value: Any, unit: str | None = None) -> str:
        if value is None:
            return "—"
        shown = format_signed(value, self.lang)
        return f"{shown}\u00a0{self.t(unit)}" if unit else shown

    def status(self, value: str | None) -> str:
        name = str(value or "unknown")
        icon = ICONS[TONES.get(name, "info")]
        return f"{icon} {self.opt('status.' + name, name)}"

    def colon(self) -> str:
        return "\u00a0:" if self.lang == "fr" else ":"


def render_summary(
    report: Mapping[str, Any],
    manifest: Mapping[str, Any] | None = None,
    *,
    lang: str = "fr",
    project: str | None = None,
) -> str:
    w = _Writer(normalise_lang(lang))
    manifest = manifest or {}
    run = report.get("run") or {}
    verdict = report.get("verdict") or {}
    lines: list[str] = []
    title = f"# {w.t('doc.title')}"
    if project:
        title += f" · {project}"
    lines += [title, "", f"{w.t('header.run')}{w.colon()} `{run.get('id')}` · {w.t('header.profile')}{w.colon()} {run.get('profile')}", ""]
    if run.get("fallback"):
        lines += [f"> **{ICONS['warn']} {w.t('banner.fallback')}**", ""]
    if run.get("partial"):
        lines += [f"> **{ICONS['warn']} {w.t('banner.partial')}**", ""]

    exit_code = int(verdict.get("exit_code", manifest.get("exit_code", 0)) or 0)
    meaning = w.opt(f"exit.{exit_code}", exit_code)
    lines += [f"## {w.t('view.verdict')}", "", f"**{w.status(verdict.get('status'))} — {w.t('verdict.exit_code')} {exit_code} ({meaning})**", ""]
    reasons = verdict.get("reasons") or []
    if reasons:
        lines += [f"{w.t('verdict.reasons')}{w.colon()}", ""] + [f"- {reason}" for reason in reasons] + [""]
    notices = verdict.get("notices") or []
    if notices:
        lines += [f"{w.t('verdict.notices')}{w.colon()}", ""] + [f"- {notice}" for notice in notices] + [""]
    stages = manifest.get("stages") or {}
    if stages:
        rows = [[f"`{name}`", w.status((stages.get(name) or {}).get("status") or "not_run"), (stages.get(name) or {}).get("message", "")] for name in STAGES]
        lines += _table([w.t("verdict.stage"), w.t("common.status"), w.t("verdict.message")], rows) + [""]

    lines += _endpoints(w, report)
    for journey in report.get("journeys") or []:
        lines += _journey(w, journey)
    lines += _adr(w, report)
    lines += _methodology(w, report)
    return "\n".join(lines).rstrip() + "\n"


def _endpoints(w: _Writer, report: Mapping[str, Any]) -> list[str]:
    block = report.get("endpoints") or {}
    journeys = report.get("journeys") or []
    lines = [f"## {w.t('view.endpoints')}", ""]
    endpoints = list(block.get("endpoints") or []) if block.get("status") == "ok" else []
    if block.get("status") == "ok":
        score = block.get("score") or {}
        mode = str(block.get("mode") or "live")
        green = sum(1 for item in endpoints if item.get("green"))
        lines.append(
            f"- {w.t('endpoints.score')}{w.colon()} **{w.n(score.get('total'))} / {w.n(score.get('max'))}**"
            f" ({w.t('endpoints.grade')} {block.get('grade') or '—'}, {w.opt('endpoints.mode.' + mode, mode)})"
            + (f" — {w.t('endpoints.green_count', green=green, total=len(endpoints))}" if endpoints else "")
        )
        if block.get("dashboard"):
            lines.append(f"- [{w.t('endpoints.link')}]({block['dashboard']})")
    else:
        lines.append(f"- {w.status(block.get('status') or 'skipped')} {w.t('endpoints.skipped')}")
    for journey in journeys:
        metrics = journey.get("metrics") or {}
        calls = (metrics.get("external_calls") or 0) + (metrics.get("internal_calls") or 0)
        budget = (journey.get("budget") or {}).get("status") or "not_configured"
        lines.append(
            f"- {w.t('view.journey', id=journey['id'])}{w.colon()} {w.status(journey.get('status'))}, "
            f"{w.n(calls)} {w.t('metric.calls').lower()}, {w.n(round((metrics.get('wire_bytes') or 0) / 1000.0, 1))} "
            f"{w.t('endpoints.col.wire_kb')}, {w.t('endpoints.col.budget').lower()} {w.status(budget)}"
        )
    all_green = bool(endpoints) and all(item.get("green") for item in endpoints)
    if all_green and any(j.get("status") == "failed" or (j.get("budget") or {}).get("status") == "failed" for j in journeys):
        lines += ["", f"> **{w.t('endpoints.headline')}**"]
    return lines + [""]


def _recommendation(w: _Writer, signal: Mapping[str, Any]) -> str:
    recommendation = signal.get("recommendation") or {}
    found = recommendation_key(recommendation, signal.get("evidence") or {})
    if found:
        return w.t(found[0], **found[1])
    return str(recommendation.get("summary") or recommendation.get("action") or "")


def _journey(w: _Writer, journey: Mapping[str, Any]) -> list[str]:
    lines = [f"## {w.t('view.journey', id=journey['id'])} — {w.status(journey.get('status'))}", ""]
    if journey.get("reason"):
        lines += [f"{w.t('journey.reason')}{w.colon()} {journey['reason']}", ""]
    metrics = journey.get("metrics") or {}
    rows = []
    for name, unit in (
        ("external_calls", None), ("internal_calls", None), ("db_calls", None), ("fan_out", None),
        ("wire_bytes", "unit.bytes"), ("decoded_bytes", "unit.bytes"), ("latency_ms", "unit.ms"), ("exclusive_ms", "unit.ms"),
    ):
        if name in metrics:
            rows.append([w.t(f"metric.{name}"), w.n(metrics.get(name), unit)])
    lines += [f"### {w.t('view.metrics')}", ""] + _table([w.t("common.metric"), w.t("common.value")], rows)
    lines += ["", w.t("metric.per_run", runs=journey.get("completed_runs", journey.get("runs")) or 0), ""]

    footprint = journey.get("footprint") or {}
    parts = []
    for key, label, unit in (("energy_wh", "footprint.energy", "unit.wh"), ("carbon_g", "footprint.carbon", "unit.g")):
        block = footprint.get(key) or {}
        if block.get("value") is None:
            parts.append(f"{w.t(label)}{w.colon()} {w.t('footprint.not_computed')}")
        else:
            parts.append(
                f"{w.t(label)}{w.colon()} **{w.n(block['value'], unit)}** ({w.t('footprint.range').lower()} "
                f"{w.n(block.get('low'))} – {w.n(block.get('high'), unit)})"
            )
    lines += [f"### {w.t('view.footprint')}", "", " · ".join(parts), "", w.t("footprint.method"), ""]

    signals = journey.get("signals") or []
    lines += [f"### {w.t('view.signals')}", ""]
    if not signals:
        lines += [w.t("signal.none"), ""]
    else:
        rows = []
        for signal in signals:
            kind = str(signal.get("kind"))
            anchors = "; ".join(
                f"{a.get('rule')} “{a.get('title')}” ({w.opt('signal.relation.' + str(a.get('relation')), a.get('relation'))})"
                for a in signal.get("anchors") or []
            )
            if signal.get("extension"):
                anchors = (anchors + " — " if anchors else "") + w.t("signal.extension")
            savings = signal.get("savings") or {}
            rows.append([
                f"{w.opt('signal.kind.' + kind, kind)} (`{signal.get('id')}`)",
                w.opt("confidence." + str(signal.get("confidence")), signal.get("confidence")),
                anchors or "—",
                w.t("signal.savings.value", calls=savings.get("calls") or 0, bytes=round(savings.get("bytes") or 0), ms=round(savings.get("ms") or 0, 1)),
                _recommendation(w, signal),
            ])
        lines += _table(
            [w.t("view.signals"), w.t("signal.confidence"), w.t("signal.rule"), w.t("signal.savings"), w.t("signal.recommendation")],
            rows,
        )
        lines += ["", w.t("signal.attribution"), ""]

    simulation = journey.get("simulation")
    lines += [f"### {w.t('view.simulation')} ({w.t('simulation.label')})", ""]
    if not simulation:
        lines += [w.t("simulation.skipped"), ""]
    else:
        if simulation.get("status") == "failed":
            lines += [f"{w.status('failed')} {w.t('simulation.failed')} {simulation.get('reason') or ''}".rstrip(), ""]
        before, after, delta = simulation.get("before") or {}, simulation.get("after") or {}, simulation.get("delta") or {}
        rows = [
            [w.t("metric.calls"), w.n(before.get("calls")), w.n(after.get("calls")), w.s(delta.get("calls"))],
            [w.t("metric.wire_bytes"), w.n(before.get("wire_bytes"), "unit.bytes"), w.n(after.get("wire_bytes"), "unit.bytes"), w.s(delta.get("wire_bytes"), "unit.bytes")],
            [w.t("metric.latency_ms"), w.n(before.get("latency_ms"), "unit.ms"), w.n(after.get("latency_ms"), "unit.ms"), w.s(delta.get("latency_ms"), "unit.ms")],
        ]
        lines += _table([w.t("common.metric"), w.t("simulation.before"), w.t("simulation.after"), w.t("simulation.delta")], rows) + [""]
        for sentence in simulation.get("assumptions") or []:
            found = known_sentence(str(sentence))
            lines.append(f"- {w.t(found[0], **found[1]) if found else sentence}")
        not_modelled = [w.opt("not_modelled." + str(item), item) for item in simulation.get("not_modelled") or []]
        if not_modelled:
            lines.append(f"- {w.t('simulation.not_modelled')}{w.colon()} {', '.join(not_modelled)}")
        projected = simulation.get("projected_budget") or {}
        if projected:
            lines.append(
                f"- {w.t('simulation.projected_title')} ({w.t('simulation.projected')}){w.colon()} {w.status(projected.get('status'))}"
            )
        lines.append("")

    budget = journey.get("budget") or {}
    lines += [f"### {w.t('view.budget')}", "", f"{w.t('budget.status')}{w.colon()} **{w.status(budget.get('status') or 'not_configured')}**", ""]
    if budget.get("rules"):
        rows = []
        for rule in budget["rules"]:
            name = str(rule.get("rule"))
            state = "advisory" if rule.get("advisory") and rule.get("status") == "failed" else rule.get("status")
            limit, actual = rule.get("limit"), rule.get("actual")
            rows.append([
                w.opt("budget.rule." + name, name),
                ", ".join(map(str, limit)) if isinstance(limit, list) else w.n(limit),
                ", ".join(map(str, actual)) if isinstance(actual, list) else w.n(actual),
                w.status(state),
            ])
        lines += _table([w.t("common.rule"), w.t("common.limit"), w.t("common.actual"), w.t("common.status")], rows) + [""]
    regressions = budget.get("regressions") or []
    if regressions:
        rows = [
            [item.get("metric"), w.n(item.get("baseline")), w.n(item.get("current")), w.s(item.get("change_pct")) + " %", w.status(item.get("status"))]
            for item in regressions
        ]
        lines += _table([w.t("budget.col.metric"), w.t("budget.col.baseline"), w.t("budget.col.current"), w.t("budget.col.change"), w.t("common.status")], rows) + [""]
    elif not budget.get("baseline"):
        lines += [w.t("budget.no_baseline"), ""]
    return lines


def _adr(w: _Writer, report: Mapping[str, Any]) -> list[str]:
    results = (report.get("adr") or {}).get("results") or []
    lines = [f"## {w.t('view.adr')}", ""]
    if not results:
        return lines + [w.t("adr.none"), ""]
    rows = []
    for result in results:
        state = "skipped" if result.get("skipped") else ("passed" if result.get("ok") else "failed")
        origin = str(result.get("origin") or "endpoints")
        rows.append([
            f"{result.get('adr') or result.get('id') or '?'} (`{result.get('file') or ''}`)",
            result.get("title") or "",
            w.opt("adr.origin." + origin, origin),
            w.status(state),
        ])
    return lines + _table([w.t("adr.col.adr"), w.t("adr.col.title"), w.t("adr.col.origin"), w.t("adr.col.result")], rows) + [""]


def _methodology(w: _Writer, report: Mapping[str, Any]) -> list[str]:
    methodology = report.get("methodology") or {}
    lines = [f"## {w.t('view.methodology')}", ""]
    lines.append(f"- {w.t('method.functional_unit')}{w.colon()} {w.t('method.functional_unit.value')}. {w.t('method.gsf_qualifier')}")
    for key in ("network_kwh_per_gb", "server_power_w", "carbon_intensity_g_per_kwh"):
        block = methodology.get(key) or {}
        if block:
            source = block.get("source") or ""
            if block.get("url"):
                source += f" <{block['url']}>"
            lines.append(
                f"- {w.t('method.coef.' + key)}{w.colon()} {w.n(block.get('value'))} "
                f"({w.n(block.get('low'))} – {w.n(block.get('high'))}) {block.get('unit') or ''}. {source}"
            )
    excluded = [w.opt("excluded." + str(item), item) for item in methodology.get("excluded") or []]
    if excluded:
        lines.append(f"- {w.t('method.excluded')}{w.colon()} {'; '.join(excluded)}")
    observers = (report.get("run") or {}).get("observers") or {}
    if observers:
        lines.append(
            f"- {w.t('method.observers')}{w.colon()} "
            + ", ".join(f"{w.t('method.observer.' + name)} {w.status(observers.get(name) or 'skipped')}" for name in ("runner", "recorder", "traces", "microcks"))
        )
    microcks = report.get("microcks") or {}
    if microcks.get("cross_check"):
        lines.append(f"- {w.t('method.microcks')}{w.colon()} {w.status(microcks['cross_check'])}")
    attribution = report.get("attribution") or {}
    agsr = attribution.get("apigreenscore") or {}
    if agsr:
        lines += ["", f"{w.t('method.attribution')}{w.colon()} {agsr.get('credit')} ({agsr.get('licence')}, <{agsr.get('url')}>)."]
    tool = report.get("tool") or {}
    lines += ["", f"_{w.t('doc.generated', version=tool.get('version', ''))}_"]
    return lines
