"""Run dashboard: one self-contained HTML file per run (P09-T01, P09-T02).

The views are rendered in Python from ``journeys-report.json`` and ``run.json``
in the order a reader needs them: verdict, endpoints against journey, then for
each journey its physical metrics, energy and CO2e, call tree, signals,
generated Arazzo, simulation and budgets, then ADRs, methodology and
provenance. Every text exists in French and English (two spans, one hidden by
CSS); a button switches language without a network. The report data is
embedded as JSON in the template (the season-1 placeholder pattern), with no
CDN, remote font or remote image, so the file works offline, on stage and as a
CI artefact. The season-1 ``dashboard/`` template is not touched (D3).
"""

from __future__ import annotations

import html
import json
import re
from importlib import resources
from typing import Any, Iterable, Mapping, Sequence

from greenapi.i18n import (
    LANGS,
    PAIRS,
    TEXTS,
    format_datetime,
    format_number,
    format_signed,
    known_sentence,
    normalise_lang,
    recommendation_key,
)

TEMPLATE_NAME = "dashboard.template.html"
STATEMENT_EN = PAIRS["method.statement"][1]

# Colours of the dashboard. Text pairs are checked at WCAG 2.2 AA (4.5:1) by
# the tests, which read this table; the CSS variables are generated from it.
PALETTE: dict[str, str] = {
    "text": "#1b1f24",
    "muted": "#4a5561",
    "background": "#ffffff",
    "surface": "#f3f5f7",
    "border": "#c9d0d8",
    "accent": "#0b4f8a",
    "pass-text": "#0a5c2a",
    "pass-bg": "#e6f4ea",
    "fail-text": "#9b1c1c",
    "fail-bg": "#fdecec",
    "warn-text": "#6b4400",
    "warn-bg": "#fff3d6",
    "skip-text": "#3f4750",
    "skip-bg": "#eceff2",
    "info-text": "#0b4f8a",
    "info-bg": "#e7f0fa",
    "mark-text": "#1b1f24",
    "mark-bg": "#fff0a8",
    "banner-text": "#5a3a00",
    "banner-bg": "#ffe2a8",
    "bar": "#3b6ea5",
    "bar-call": "#7a8fa6",
    "focus": "#b35c00",
}

TEXT_PAIRS: tuple[tuple[str, str], ...] = (
    ("text", "background"),
    ("text", "surface"),
    ("muted", "background"),
    ("muted", "surface"),
    ("accent", "background"),
    ("accent", "surface"),
    ("pass-text", "pass-bg"),
    ("fail-text", "fail-bg"),
    ("warn-text", "warn-bg"),
    ("skip-text", "skip-bg"),
    ("info-text", "info-bg"),
    ("mark-text", "mark-bg"),
    ("banner-text", "banner-bg"),
)

ICONS = {"pass": "\u2714", "fail": "\u2716", "warn": "\u26a0", "skip": "\u2013", "info": "\u2139"}

TONES = {
    "passed": "pass", "ok": "pass", "completed": "pass", "match": "pass", "green": "pass",
    "would_pass": "pass", "accepted": "pass",
    "failed": "fail", "would_fail": "fail", "mismatch": "fail", "not_green": "fail",
    "partial": "warn", "advisory": "warn", "unreliable": "warn", "shared": "warn",
    "skipped": "skip", "not_run": "skip", "not_configured": "skip", "unavailable": "skip", "unknown": "skip",
}

STAGES = ("endpoints", "record", "mock", "model", "replay", "analyze", "simulate", "gate")
METRICS = (
    ("external_calls", None),
    ("internal_calls", None),
    ("db_calls", None),
    ("fan_out", None),
    ("wire_bytes", "unit.bytes"),
    ("decoded_bytes", "unit.bytes"),
    ("latency_ms", "unit.ms"),
    ("exclusive_ms", "unit.ms"),
)
OBSERVERS = ("runner", "recorder", "traces", "microcks")
EXPRESSION = re.compile(
    r"\$(?:inputs|steps|response|request|statusCode|outputs|sourceDescriptions|workflows|components|url|method)"
    r"[A-Za-z0-9_.\-#/]*"
)


# -- small HTML helpers -----------------------------------------------------
def colon() -> str:
    return bi("\u00a0:", ":")


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def bi(fr: str, en: str, key: str | None = None) -> str:
    """Both language forms (already HTML); one span when they are equal."""

    marker = f' data-k="{esc(key)}"' if key else ""
    if fr == en and not key:
        return fr
    return f'<span class="t-fr" lang="fr"{marker}>{fr}</span><span class="t-en" lang="en"{marker}>{en}</span>'


def t(key: str, **params: Any) -> str:
    """Dictionary text in both languages; parameters are escaped and localised."""

    forms = []
    for lang in LANGS:
        values = {name: _param(value, lang) for name, value in params.items()}
        template = esc(TEXTS[lang][key])
        forms.append(template.format_map(_Defaulting(values)) if params else template)
    return bi(forms[0], forms[1], key)


class _Defaulting(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def _param(value: Any, lang: str) -> str:
    if isinstance(value, Localised):
        return value.forms[lang]
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return esc(format_number(value, lang))
    return esc(value)


class Localised:
    """A parameter already rendered per language (HTML)."""

    def __init__(self, fr: str, en: str) -> None:
        self.forms = {"fr": fr, "en": en}


def num(value: Any, digits: int | None = None, unit_key: str | None = None) -> str:
    if value is None:
        return "—"
    forms = []
    for lang in LANGS:
        shown = esc(format_number(value, lang, digits))
        if unit_key:
            shown += "\u00a0" + esc(TEXTS[lang][unit_key])
        forms.append(shown)
    return bi(forms[0], forms[1])


def signed(value: Any, digits: int | None = None, unit_key: str | None = None) -> str:
    if value is None:
        return "—"
    forms = []
    for lang in LANGS:
        shown = esc(format_signed(value, lang, digits))
        if unit_key:
            shown += "\u00a0" + esc(TEXTS[lang][unit_key])
        forms.append(shown)
    return bi(forms[0], forms[1])


def pct(value: Any) -> str:
    if value is None:
        return ""
    return " (" + signed(value, 1) + "\u00a0%)"


def when(value: str | None) -> str:
    return bi(esc(format_datetime(value, "fr")), esc(format_datetime(value, "en")))


def raw_en(value: Any) -> str:
    """A text from the report, kept in its original (English) wording."""

    return f'<span lang="en">{esc(value)}</span>'


def status(value: str | None, *, key: str | None = None) -> str:
    name = str(value or "unknown")
    tone = TONES.get(name, "info")
    label_key = key or f"status.{name}"
    label = t(label_key) if label_key in PAIRS else esc(name)
    return (
        f'<span class="status tone-{tone}"><span class="icon" aria-hidden="true">{ICONS[tone]}</span> '
        f'<span class="label">{label}</span></span>'
    )


def bool_status(flag: bool | None, yes_key: str = "common.yes", no_key: str = "common.no") -> str:
    if flag is None:
        return status("unknown")
    tone = "pass" if flag else "skip"
    return (
        f'<span class="status tone-{tone}"><span class="icon" aria-hidden="true">{ICONS[tone]}</span> '
        f'<span class="label">{t(yes_key if flag else no_key)}</span></span>'
    )


def section(anchor: str, title_html: str, body: str, *, level: int = 2, css: str = "card") -> str:
    heading = f"h{level}"
    return (
        f'<section id="{esc(anchor)}" class="{css}" aria-labelledby="{esc(anchor)}-title">'
        f'<{heading} id="{esc(anchor)}-title">{title_html}</{heading}>{body}</section>'
    )


def table(headers: Sequence[str], rows: Iterable[Sequence[str]], *, caption: str | None = None, css: str = "") -> str:
    head = "".join(f'<th scope="col">{cell}</th>' for cell in headers)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    cap = f"<caption>{caption}</caption>" if caption else ""
    return f'<div class="table-wrap"><table class="{css}">{cap}<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def slug(value: Any) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "-", str(value)) or "x"


def code(value: Any) -> str:
    return f"<code>{esc(value)}</code>"


def code_path(value: Any) -> str:
    """A path in code style that may wrap after each slash, never inside a word."""

    return "<code class=\"path\">" + esc(value).replace("/", "/<wbr>") + "</code>"


def _value_html(value: Any) -> str:
    if isinstance(value, bool):
        return t("common.yes" if value else "common.no")
    if isinstance(value, (int, float)):
        return num(value)
    if isinstance(value, list):
        return ", ".join(_value_html(item) for item in value) if value else "—"
    if isinstance(value, dict):
        return ", ".join(f"{esc(k)}: {_value_html(v)}" for k, v in value.items())
    return esc(value)


# -- views -----------------------------------------------------------------
def _header(report: Mapping[str, Any], manifest: Mapping[str, Any], project: str | None) -> str:
    run = report.get("run") or {}
    meta = manifest.get("run") or {}
    items = []
    if project:
        items.append((t("header.project"), esc(project)))
    items.append((t("header.run"), code(run.get("id"))))
    items.append((t("header.profile"), esc(run.get("profile"))))
    items.append((t("header.started"), when(meta.get("started_at") or run.get("timestamp"))))
    if meta.get("duration_s") is not None:
        items.append((t("header.duration"), num(meta["duration_s"], 1, "unit.s")))
    facts = "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in items)
    button = (
        '<button type="button" id="lang-toggle" class="lang-toggle">'
        '<span class="t-fr" lang="en">English</span><span class="t-en" lang="fr">Français</span>'
        f'<span class="visually-hidden">{t("doc.lang_switch")}</span></button>'
    )
    return (
        f'<header class="page-header"><div class="title-row"><h1>{t("doc.title")}</h1>{button}</div>'
        f'<dl class="facts">{facts}</dl></header>'
    )


def _banners(report: Mapping[str, Any]) -> str:
    run = report.get("run") or {}
    banners = []
    if run.get("fallback"):
        banners.append(
            f'<p class="banner" role="note"><span class="icon" aria-hidden="true">{ICONS["warn"]}</span> '
            f'<strong>{t("banner.fallback")}</strong></p>'
        )
    if run.get("partial"):
        banners.append(
            f'<p class="banner" role="note"><span class="icon" aria-hidden="true">{ICONS["warn"]}</span> '
            f'<strong>{t("banner.partial")}</strong></p>'
        )
    return "".join(banners)


def _nav(report: Mapping[str, Any], lang: str) -> str:
    links = [("verdict", t("view.verdict")), ("endpoints", t("view.endpoints"))]
    for journey in report.get("journeys") or []:
        links.append((f"journey-{slug(journey['id'])}", t("view.journey", id=journey["id"])))
    links += [("adr", t("view.adr")), ("methodology", t("view.methodology"))]
    items = "".join(f'<li><a href="#{esc(anchor)}">{label}</a></li>' for anchor, label in links)
    return (
        f'<nav class="toc" aria-label="{esc(TEXTS[lang]["doc.nav"])}" data-label-fr="{esc(TEXTS["fr"]["doc.nav"])}" '
        f'data-label-en="{esc(TEXTS["en"]["doc.nav"])}"><ol>{items}</ol></nav>'
    )


def _verdict(report: Mapping[str, Any], manifest: Mapping[str, Any]) -> str:
    verdict = report.get("verdict") or {}
    code_value = int(verdict.get("exit_code", manifest.get("exit_code", 0)) or 0)
    meaning = t(f"exit.{code_value}") if f"exit.{code_value}" in PAIRS else esc(code_value)
    head = (
        f'<p class="verdict-line">{status(verdict.get("status") or ("passed" if code_value == 0 else "failed"))} '
        f'<span class="exit">{t("verdict.exit_code")} <strong>{code_value}</strong> — {meaning}</span></p>'
    )
    reasons = verdict.get("reasons") or []
    if reasons:
        body = f'<h3>{t("verdict.reasons")}</h3><ul class="reasons">' + "".join(f"<li>{raw_en(reason)}</li>" for reason in reasons) + "</ul>"
    else:
        body = f'<p>{t("verdict.no_reason")}</p>'
    notices = verdict.get("notices") or []
    if notices:
        body += f'<h3>{t("verdict.notices")}</h3><ul class="notices">' + "".join(f"<li>{raw_en(notice)}</li>" for notice in notices) + "</ul>"
    stages = manifest.get("stages") or {}
    rows = []
    for name in STAGES:
        stage = stages.get(name)
        if stage is None:
            rows.append([code(name), status("not_run"), ""])
        else:
            rows.append([code(name), status(stage.get("status")), raw_en(stage.get("message") or "")])
    pipeline = table([t("verdict.stage"), t("common.status"), t("verdict.message")], rows, css="stages")
    body += f'<details class="pipeline"><summary>{t("verdict.pipeline")}</summary>{pipeline}</details>'
    return section("verdict", t("view.verdict"), head + body, css="card verdict")


def _journey_budget_status(journey: Mapping[str, Any]) -> str:
    return str((journey.get("budget") or {}).get("status") or "not_configured")


def _endpoints(report: Mapping[str, Any]) -> str:
    block = report.get("endpoints") or {}
    journeys = report.get("journeys") or []
    if block.get("status") != "ok":
        left = f'<p>{status(block.get("status") or "skipped")} {t("endpoints.skipped")}</p>'
        if block.get("reason"):
            left += f"<p>{raw_en(block['reason'])}</p>"
        endpoints: list[Mapping[str, Any]] = []
    else:
        score = block.get("score") or {}
        endpoints = list(block.get("endpoints") or [])
        green = sum(1 for item in endpoints if item.get("green"))
        mode = str(block.get("mode") or "live")
        facts = [
            (t("endpoints.score"), f'<strong>{num(score.get("total"))}</strong> / {num(score.get("max"))}'),
            (t("endpoints.grade"), esc(block.get("grade") or "—")),
            (t("endpoints.mode"), t(f"endpoints.mode.{mode}") if f"endpoints.mode.{mode}" in PAIRS else esc(mode)),
            (t("endpoints.min_score"), num(block.get("min_score")) if block.get("min_score") is not None else t("endpoints.none")),
        ]
        left = '<dl class="facts">' + "".join(f"<div><dt>{a}</dt><dd>{b}</dd></div>" for a, b in facts) + "</dl>"
        if endpoints:
            left += f'<p>{t("endpoints.green_count", green=green, total=len(endpoints))}</p>'
            rows = []
            for item in endpoints:
                failed = [rule for rule in item.get("rules") or [] if rule.get("passed") is False]
                rules = ", ".join(code(rule.get("rule")) for rule in failed) or "—"
                rows.append([code_path(item.get("endpoint")), status("green" if item.get("green") else "not_green"), rules])
            left += table([t("endpoints.col.endpoint"), t("endpoints.col.status"), t("endpoints.col.rules")], rows, css="endpoints")
        if block.get("green_definition"):
            left += f'<details><summary>{t("endpoints.green_definition")}</summary><p>{raw_en(block["green_definition"])}</p></details>'
        if block.get("dashboard"):
            left += f'<p><a href="{esc(block["dashboard"])}">{t("endpoints.link")}</a></p>'
    rows = []
    for journey in journeys:
        metrics = journey.get("metrics") or {}
        calls = (metrics.get("external_calls") or 0) + (metrics.get("internal_calls") or 0)
        rows.append([
            f'<a href="#journey-{esc(slug(journey["id"]))}">{esc(journey["id"])}</a>',
            status(journey.get("status")),
            num(calls),
            num(round((metrics.get("wire_bytes") or 0) / 1000.0, 1)),
            status(_journey_budget_status(journey)),
            num(len(journey.get("signals") or [])),
        ])
    right = (
        table(
            [t("endpoints.col.journey"), t("common.status"), t("endpoints.col.calls"), t("endpoints.col.wire_kb"),
             t("endpoints.col.budget"), t("endpoints.col.signals")],
            rows,
        )
        if rows
        else f"<p>{t('journey.none')}</p>"
    )
    headline = ""
    all_green = bool(endpoints) and all(item.get("green") for item in endpoints)
    journey_not_green = any(
        j.get("status") == "failed" or _journey_budget_status(j) == "failed" for j in journeys
    )
    if all_green and journey_not_green:
        headline = f'<p class="headline"><strong>{t("endpoints.headline")}</strong></p>'
    body = (
        f'{headline}<div class="split"><div><h3>{t("endpoints.side")}</h3>{left}</div>'
        f'<div><h3>{t("endpoints.journey_side")}</h3>{right}</div></div>'
    )
    return section("endpoints", t("view.endpoints"), body)


def _metrics(journey: Mapping[str, Any], anchor: str) -> str:
    metrics = journey.get("metrics") or {}
    rows = []
    for name, unit in METRICS:
        if name not in metrics:
            continue
        rows.append([t(f"metric.{name}"), num(metrics.get(name), unit_key=unit)])
    facts = [
        (t("journey.status"), status(journey.get("status"))),
        (t("journey.runs"), num(journey.get("completed_runs", journey.get("runs")))),
        (t("journey.origin"), t(f"journey.origin.{journey.get('origin')}") if f"journey.origin.{journey.get('origin')}" in PAIRS else esc(journey.get("origin"))),
        (t("journey.traces"), bool_status((journey.get("observation") or {}).get("traces"))),
        (t("journey.db_spans"), bool_status((journey.get("observation") or {}).get("database_spans"))),
        (t("journey.uncorrelated"), num(journey.get("uncorrelated_calls") or 0)),
    ]
    head = '<dl class="facts">' + "".join(f"<div><dt>{a}</dt><dd>{b}</dd></div>" for a, b in facts) + "</dl>"
    if journey.get("reason"):
        head += f'<p><strong>{t("journey.reason")}</strong>{colon()} {raw_en(journey["reason"])}</p>'
    warnings = journey.get("warnings") or []
    if warnings:
        head += f'<h4>{t("journey.warnings")}</h4><ul>' + "".join(f"<li>{raw_en(w)}</li>" for w in warnings) + "</ul>"
    body = head + table([t("common.metric"), t("common.value")], rows, css="metrics")
    body += f'<p class="muted">{t("metric.per_run", runs=journey.get("completed_runs", journey.get("runs")) or 0)}</p>'
    return section(anchor, t("view.metrics"), body, level=3, css="view")


def _range(block: Mapping[str, Any] | None, unit_key: str) -> tuple[str, str]:
    block = block or {}
    if block.get("value") is None:
        return t("footprint.not_computed"), "—"
    central = num(block.get("value"), unit_key=unit_key)
    spread = num(block.get("low")) + " – " + num(block.get("high"), unit_key=unit_key)
    return central, spread


def _footprint(journey: Mapping[str, Any], anchor: str) -> str:
    footprint = journey.get("footprint") or {}
    energy, energy_range = _range(footprint.get("energy_wh"), "unit.wh")
    carbon, carbon_range = _range(footprint.get("carbon_g"), "unit.g")
    rows = [
        [t("footprint.energy"), energy, energy_range],
        [t("footprint.carbon"), carbon, carbon_range],
    ]
    body = f'<p>{t("footprint.method")}</p>'
    body += table([t("common.metric"), t("footprint.central"), t("footprint.range")], rows, css="footprint")
    breakdown = footprint.get("breakdown") or {}
    if breakdown:
        network, network_range = _range(breakdown.get("network_wh"), "unit.wh")
        server, server_range = _range(breakdown.get("server_wh"), "unit.wh")
        parts = [
            [t("footprint.network"), network, network_range],
            [t("footprint.server"), server, server_range],
            [t("footprint.mock"), num(breakdown.get("mock_wh"), unit_key="unit.wh"), "—"],
        ]
        body += f'<details><summary>{t("footprint.breakdown")}</summary>' + table(
            [t("common.metric"), t("footprint.central"), t("footprint.range")], parts
        ) + "</details>"
    notes = footprint.get("notes") or []
    if notes:
        body += "<ul>" + "".join(f"<li>{raw_en(note)}</li>" for note in notes) + "</ul>"
    return section(anchor, t("view.footprint"), body, level=3, css="view")


def _bar(value: float, maximum: float, css: str) -> str:
    width = 0.0 if maximum <= 0 else max(1.0, min(100.0, value / maximum * 100.0))
    return (
        f'<svg class="bar {css}" viewBox="0 0 100 6" preserveAspectRatio="none" aria-hidden="true" focusable="false">'
        f'<rect x="0" y="0" width="{width:.1f}" height="6" rx="1"></rect></svg>'
    )


def _group_calls(calls: Sequence[Mapping[str, Any]]) -> list[list[Mapping[str, Any]]]:
    groups: dict[tuple[Any, ...], list[Mapping[str, Any]]] = {}
    for call in calls:
        key = (call.get("service"), call.get("operation"), call.get("kind"), call.get("mode"))
        groups.setdefault(key, []).append(call)
    return list(groups.values())


def _correlation_badges(group: Sequence[Mapping[str, Any]]) -> str:
    badges = []
    for correlation in sorted({str(call.get("correlation")) for call in group}):
        key = f"calltree.correlation.{correlation}"
        tone = "info" if correlation in ("traceparent", "header") else "warn"
        label = t(key) if key in PAIRS else esc(correlation)
        badges.append(f'<span class="badge tone-{tone}">{label}</span>')
    return "".join(badges)


def _calltree(journey: Mapping[str, Any], anchor: str) -> str:
    steps = journey.get("steps") or []
    if not steps:
        return section(anchor, t("view.calltree"), f"<p>{t('calltree.no_calls')}</p>", level=3, css="view")
    maximum = max(
        [float(step.get("latency_ms") or 0) for step in steps]
        + [float(call.get("latency_ms") or 0) for step in steps for call in step.get("internal_calls") or []]
        + [1.0]
    )
    items = []
    for step in steps:
        attempts = int(step.get("attempts") or 1)
        head = (
            f'<div class="node step-node"><span class="name">{t("calltree.step", step=step.get("stepId"))}</span> '
            f'{code(step.get("operation"))} <span class="http">{esc(step.get("status"))}</span> '
            f'<span class="figure">{num(step.get("latency_ms"), unit_key="unit.ms")}</span> '
            f'<span class="figure">{num(step.get("wire_bytes"), unit_key="unit.bytes")}</span>'
            + (f' <span class="badge tone-warn">{t("calltree.attempts", count=attempts)}</span>' if attempts > 1 else "")
            + _bar(float(step.get("latency_ms") or 0), maximum, "bar-step")
            + "</div>"
        )
        calls = step.get("internal_calls") or []
        if calls:
            children = []
            for group in _group_calls(calls):
                first = group[0]
                count = len(group)
                total_bytes = sum(float(call.get("wire_bytes") or 0) for call in group)
                mean_ms = sum(float(call.get("latency_ms") or 0) for call in group) / count
                mode = str(first.get("mode") or "real")
                kind = str(first.get("kind") or "http")
                used = len(first.get("fields_used") or [])
                total = int(first.get("fields_total") or 0)
                repeat = f' <span class="badge tone-warn">×{count} · {t("calltree.group", count=count)}</span>' if count > 1 else ""
                children.append(
                    f'<li><div class="node call-node"><span class="badge tone-skip">{t("calltree.kind." + kind) if "calltree.kind." + kind in PAIRS else esc(kind)}</span> '
                    f'{code(first.get("service"))} {code(first.get("operation"))}{repeat} '
                    f'<span class="badge tone-skip">{t("calltree.mode." + mode) if "calltree.mode." + mode in PAIRS else esc(mode)}</span> '
                    f'{_correlation_badges(group)} '
                    f'<span class="figure">{num(mean_ms, unit_key="unit.ms")}</span> '
                    f'<span class="figure">{num(total_bytes, unit_key="unit.bytes")}</span>'
                    + (f' <span class="figure">{t("calltree.fields", used=used, total=total)}</span>' if total else "")
                    + _bar(mean_ms, maximum, "bar-call")
                    + "</div></li>"
                )
            head += '<ol class="calls">' + "".join(children) + "</ol>"
        else:
            head += f'<p class="muted">{t("calltree.no_calls")}</p>'
        items.append(f"<li>{head}</li>")
    body = f'<p class="muted">{t("calltree.legend")}</p><ol class="calltree">' + "".join(items) + "</ol>"
    return section(anchor, t("view.calltree"), body, level=3, css="view")


def _recommendation(signal: Mapping[str, Any]) -> str:
    recommendation = signal.get("recommendation") or {}
    found = recommendation_key(recommendation, signal.get("evidence") or {})
    if found:
        key, params = found
        text_html = t(key, **params)
    else:
        text_html = raw_en(recommendation.get("summary") or recommendation.get("action") or "")
    parts = [f'<p><strong>{t("signal.recommendation")}</strong>{colon()} {text_html}</p>']
    extra = []
    if recommendation.get("priority"):
        priority = str(recommendation["priority"])
        extra.append(f'{t("signal.priority")}{colon()} ' + (t(f"priority.{priority}") if f"priority.{priority}" in PAIRS else esc(priority)))
    if recommendation.get("adr_template"):
        extra.append(f'{t("signal.adr_template")}{colon()} {code(recommendation["adr_template"])}')
    if extra:
        parts.append('<p class="muted">' + " · ".join(extra) + "</p>")
    return "".join(parts)


def _anchors(signal: Mapping[str, Any]) -> str:
    lines = []
    for anchor in signal.get("anchors") or []:
        relation = str(anchor.get("relation") or "")
        relation_html = t(f"signal.relation.{relation}") if f"signal.relation.{relation}" in PAIRS else esc(relation)
        lines.append(
            f'<li>{code(anchor.get("rule"))} <q lang="en" class="rule-title">{esc(anchor.get("title"))}</q> '
            f'({relation_html}) — <span class="source" lang="en">{esc(anchor.get("source"))}</span></li>'
        )
    body = f'<p><strong>{t("signal.rule")}</strong></p>'
    body += "<ul>" + "".join(lines) + "</ul>" if lines else ""
    if signal.get("extension"):
        body += (
            f'<p><span class="badge tone-info">{t("signal.extension")}</span> '
            f'<span class="muted">{t("signal.extension_note")}</span></p>'
        )
    return body


def _signals(journey: Mapping[str, Any], anchor: str) -> str:
    signals = journey.get("signals") or []
    if not signals:
        body = f"<p>{t('signal.none')}</p>"
    else:
        cards = []
        for signal in signals:
            kind = str(signal.get("kind"))
            title = t(f"signal.kind.{kind}") if f"signal.kind.{kind}" in PAIRS else esc(kind)
            confidence = str(signal.get("confidence") or "low")
            confidence_html = t(f"confidence.{confidence}") if f"confidence.{confidence}" in PAIRS else esc(confidence)
            evidence = signal.get("evidence") or {}
            facts = "".join(f"<div><dt>{code(key)}</dt><dd>{_value_html(value)}</dd></div>" for key, value in evidence.items())
            savings = signal.get("savings") or {}
            savings_html = t(
                "signal.savings.value",
                calls=savings.get("calls") or 0,
                bytes=round(savings.get("bytes") or 0),
                ms=round(savings.get("ms") or 0, 1),
            )
            cards.append(
                f'<article class="signal" aria-labelledby="{esc(anchor)}-{esc(slug(signal.get("id")))}">'
                f'<h4 id="{esc(anchor)}-{esc(slug(signal.get("id")))}">{title} {code(signal.get("id"))}</h4>'
                f'<p><strong>{t("signal.confidence")}</strong>{colon()} <span class="badge tone-info">{confidence_html}</span></p>'
                f'{_anchors(signal)}'
                f'<details><summary>{t("signal.evidence")}</summary><dl class="evidence">{facts}</dl></details>'
                f'<p><strong>{t("signal.savings")}</strong>{colon()} {savings_html}</p>'
                f"{_recommendation(signal)}</article>"
            )
        body = f'<p>{t("signal.count", count=len(signals))}</p>' + "".join(cards)
    assessability = journey.get("assessability") or {}
    if assessability:
        rows = []
        for kind, item in sorted(assessability.items()):
            label = t(f"signal.kind.{kind}") if f"signal.kind.{kind}" in PAIRS else esc(kind)
            state = bool_status(item.get("assessable"), "journey.assessable", "journey.not_assessable")
            rows.append([label, state, raw_en(item.get("reason") or "")])
        body += f'<details><summary>{t("journey.assessability")}</summary>' + table(
            [t("view.signals"), t("common.status"), t("journey.reason")], rows
        ) + "</details>"
    body += f'<p class="muted">{t("signal.attribution")}</p>'
    return section(anchor, t("view.signals"), body, level=3, css="view")


def highlight_arazzo(text_value: str) -> str:
    escaped = esc(text_value)
    return EXPRESSION.sub(lambda match: f'<mark class="expr">{match.group(0)}</mark>', escaped)


def _arazzo(journey: Mapping[str, Any], anchor: str, document: str | None) -> str:
    info = journey.get("arazzo") or {}
    file_name = str(info.get("file") or "")
    if not document:
        return section(anchor, t("view.arazzo"), f"<p>{t('arazzo.missing')}</p>", level=3, css="view")
    base = file_name.rsplit("/", 1)[-1] or f"{journey['id']}.arazzo.yaml"
    code_id = f"{anchor}-source"
    facts = [
        (t("journey.origin"), t(f"journey.origin.{info.get('origin')}") if f"journey.origin.{info.get('origin')}" in PAIRS else esc(info.get("origin"))),
        (t("arazzo.lint"), status(info.get("lint") or "skipped")),
    ]
    if info.get("links") is not None:
        facts.append((t("common.details"), t("arazzo.links", count=info.get("links"))))
    body = '<dl class="facts">' + "".join(f"<div><dt>{a}</dt><dd>{b}</dd></div>" for a, b in facts) + "</dl>"
    body += f'<p class="muted">{t("arazzo.readonly")}</p>'
    body += (
        f'<p><button type="button" class="download" data-download="{esc(code_id)}" data-filename="{esc(base)}">'
        f'{t("arazzo.download", file=base)}</button></p>'
    )
    body += (
        f'<details><summary>{t("arazzo.show")}</summary>'
        f'<pre class="arazzo"><code id="{esc(code_id)}">{highlight_arazzo(document)}</code></pre></details>'
    )
    return section(anchor, t("view.arazzo"), body, level=3, css="view")


def _transform(item: Mapping[str, Any]) -> str:
    name = str(item.get("transform"))
    label = t(f"transform.{name}") if f"transform.{name}" in PAIRS else esc(name)
    details = []
    if item.get("removed_calls"):
        details.append(t("simulation.removed", count=item["removed_calls"]))
    if item.get("calls"):
        details.append(t("simulation.touched", count=item["calls"]))
    if item.get("operation"):
        details.append(code(item["operation"]))
    if item.get("fields"):
        details.append(", ".join(code(field) for field in item["fields"]))
    signal = f" ← {code(item['signal'])}" if item.get("signal") else ""
    return f"<li><strong>{label}</strong>{signal}" + (" — " + " · ".join(details) if details else "") + "</li>"


def _rules_table(rules: Sequence[Mapping[str, Any]]) -> str:
    rows = []
    for rule in rules:
        name = str(rule.get("rule"))
        label = t(f"budget.rule.{name}") if f"budget.rule.{name}" in PAIRS else code(name)
        state = "advisory" if rule.get("advisory") and rule.get("status") == "failed" else rule.get("status")
        rows.append([label, _value_html(rule.get("limit")), _value_html(rule.get("actual")), status(state), raw_en(rule.get("reason") or "")])
    return table([t("common.rule"), t("common.limit"), t("common.actual"), t("common.status"), t("journey.reason")], rows, css="rules")


def _simulation(journey: Mapping[str, Any], anchor: str) -> str:
    simulation = journey.get("simulation")
    if not simulation:
        return section(anchor, t("view.simulation"), f"<p>{status('skipped')} {t('simulation.skipped')}</p>", level=3, css="view")
    body = (
        f'<p class="sim-label"><span class="badge tone-info big">{t("simulation.label")}</span> '
        f'<span class="muted">{t("simulation.level")}</span></p>'
    )
    if simulation.get("status") == "failed":
        body += f'<p>{status("failed")} {t("simulation.failed")}</p>'
        if simulation.get("reason"):
            body += f"<p>{raw_en(simulation['reason'])}</p>"
    before, after, delta = simulation.get("before") or {}, simulation.get("after") or {}, simulation.get("delta") or {}
    rows = [
        [t("metric.calls"), num(before.get("calls")), num(after.get("calls")), signed(delta.get("calls")) + pct(delta.get("calls_pct"))],
        [t("metric.wire_bytes"), num(before.get("wire_bytes"), unit_key="unit.bytes"), num(after.get("wire_bytes"), unit_key="unit.bytes"),
         signed(delta.get("wire_bytes"), unit_key="unit.bytes") + pct(delta.get("wire_bytes_pct"))],
        [t("metric.latency_ms"), num(before.get("latency_ms"), unit_key="unit.ms"), num(after.get("latency_ms"), unit_key="unit.ms"),
         signed(delta.get("latency_ms"), unit_key="unit.ms")],
    ]
    for key, unit in (("energy_wh", "unit.wh"), ("carbon_g", "unit.g")):
        block = delta.get(key) or {}
        if block.get("value") is not None:
            spread = signed(block.get("low")) + " … " + signed(block.get("high"), unit_key=unit)
            rows.append([t(f"metric.{key}"), "—", "—", signed(block.get("value"), unit_key=unit) + f' <span class="muted">({spread})</span>'])
    body += table([t("common.metric"), t("simulation.before"), t("simulation.after"), t("simulation.delta")], rows, css="simulation")
    applied = simulation.get("applied") or []
    if applied:
        body += f'<h4>{t("simulation.applied")}</h4><ul>' + "".join(_transform(item) for item in applied) + "</ul>"
    assumptions = simulation.get("assumptions") or []
    if assumptions:
        items = []
        for sentence in assumptions:
            found = known_sentence(str(sentence))
            items.append(f"<li>{t(found[0], **found[1]) if found else raw_en(sentence)}</li>")
        body += f'<h4>{t("simulation.assumptions")}</h4><ul>' + "".join(items) + "</ul>"
    not_modelled = simulation.get("not_modelled") or []
    if not_modelled:
        items = [
            f"<li>{t('not_modelled.' + item) if 'not_modelled.' + str(item) in PAIRS else raw_en(item)}</li>" for item in not_modelled
        ]
        body += f'<h4>{t("simulation.not_modelled")}</h4><ul>' + "".join(items) + "</ul>"
    projected = simulation.get("projected_budget") or {}
    if projected:
        body += (
            f'<h4>{t("simulation.projected_title")} <span class="badge tone-info">{t("simulation.projected")}</span></h4>'
            f'<p>{status(projected.get("status") or "not_configured")}</p>'
        )
        if projected.get("rules"):
            body += _rules_table(projected["rules"])
    plans = [(simulation.get("baseline_plan"), "simulation.baseline_plan"), (simulation.get("optimised_plan"), "simulation.optimised_plan")]
    links = [f'<li><a href="{esc(path)}">{t(key)}</a> {code(path)}</li>' for path, key in plans if path]
    if links:
        body += f'<h4>{t("simulation.plans")}</h4><ul>' + "".join(links) + "</ul>"
    return section(anchor, t("view.simulation"), body, level=3, css="view")


def _budget(journey: Mapping[str, Any], anchor: str) -> str:
    budget = journey.get("budget") or {}
    state = str(budget.get("status") or "not_configured")
    body = f'<p><strong>{t("budget.status")}</strong>{colon()} {status(state)}</p>'
    if state == "not_configured":
        body += f'<p>{t("budget.not_configured")}</p>'
    if budget.get("rules"):
        body += _rules_table(budget["rules"])
    baseline = budget.get("baseline")
    body += f'<h4>{t("budget.regressions")}</h4>'
    if baseline:
        body += f'<p>{t("budget.baseline_run")}{colon()} {code(baseline.get("run"))}</p>'
    regressions = budget.get("regressions") or []
    if regressions:
        rows = [
            [code(item.get("metric")), num(item.get("baseline")), num(item.get("current")),
             signed(item.get("change_pct"), 1) + "\u00a0%", num(item.get("limit_pct")) + "\u00a0%", status(item.get("status"))]
            for item in regressions
        ]
        body += table(
            [t("budget.col.metric"), t("budget.col.baseline"), t("budget.col.current"), t("budget.col.change"), t("budget.col.limit"), t("common.status")],
            rows,
        )
    elif not baseline:
        body += f'<p class="muted">{t("budget.no_baseline")}</p>'
    return section(anchor, t("view.budget"), body, level=3, css="view")


def _journey(journey: Mapping[str, Any], arazzo_texts: Mapping[str, str]) -> str:
    anchor = f"journey-{slug(journey['id'])}"
    views = [
        _metrics(journey, f"{anchor}-metrics"),
        _footprint(journey, f"{anchor}-footprint"),
        _calltree(journey, f"{anchor}-calltree"),
        _signals(journey, f"{anchor}-signals"),
        _arazzo(journey, f"{anchor}-arazzo", arazzo_texts.get(journey["id"])),
        _simulation(journey, f"{anchor}-simulation"),
        _budget(journey, f"{anchor}-budget"),
    ]
    links = "".join(
        f'<li><a href="#{anchor}-{name}">{t("view." + name)}</a></li>'
        for name in ("metrics", "footprint", "calltree", "signals", "arazzo", "simulation", "budget")
    )
    subnav = f'<nav class="subnav" aria-labelledby="{anchor}-title"><ol>{links}</ol></nav>'
    return section(anchor, t("view.journey", id=journey["id"]) + " " + status(journey.get("status")), subnav + "".join(views), css="card journey")


def _adr(report: Mapping[str, Any]) -> str:
    adr = report.get("adr") or {}
    results = adr.get("results") or []
    if not results:
        return section("adr", t("view.adr"), f"<p>{status(adr.get('status') or 'skipped')} {t('adr.none')}</p>")
    rows = []
    for result in results:
        origin = str(result.get("origin") or "endpoints")
        if result.get("skipped"):
            state = "skipped"
        else:
            state = "passed" if result.get("ok") else "failed"
        reasons = "; ".join(str(check.get("reason")) for check in result.get("checks") or [] if check.get("reason") and not check.get("ok"))
        rows.append([
            code(result.get("adr") or result.get("id") or "?") + (f" {code(result.get('file'))}" if result.get("file") else ""),
            esc(result.get("title") or ""),
            t(f"adr.origin.{origin}") if f"adr.origin.{origin}" in PAIRS else esc(origin),
            status(state),
            raw_en(reasons) if reasons else "",
        ])
    body = f'<p>{status(adr.get("status") or "unknown")}</p>' + table(
        [t("adr.col.adr"), t("adr.col.title"), t("adr.col.origin"), t("adr.col.result"), t("journey.reason")], rows
    )
    return section("adr", t("view.adr"), body)


def _coefficient_rows(methodology: Mapping[str, Any]) -> list[list[str]]:
    rows = []
    for key in ("network_kwh_per_gb", "server_power_w", "carbon_intensity_g_per_kwh"):
        block = methodology.get(key) or {}
        if not block:
            continue
        source = raw_en(block.get("source") or "")
        if block.get("url"):
            source += " " + code(block["url"])
        if block.get("year"):
            source += f' ({t("method.year", year=block["year"])})'
        rows.append([
            t(f"method.coef.{key}"), num(block.get("value")), num(block.get("low")), num(block.get("high")),
            raw_en(block.get("unit") or ""), source,
        ])
    if methodology.get("mock_wh_per_call") is not None:
        rows.append([t("method.coef.mock_wh_per_call"), num(methodology["mock_wh_per_call"]), "—", "—", "Wh", ""])
    return rows


def _methodology(report: Mapping[str, Any], manifest: Mapping[str, Any]) -> str:
    methodology = report.get("methodology") or {}
    unit = str(methodology.get("functional_unit") or "completed journey")
    unit_html = t("method.functional_unit.value") if unit == "completed journey" else raw_en(unit)
    body = f'<p><strong>{t("method.functional_unit")}</strong>{colon()} {unit_html}. {t("method.gsf_qualifier")}</p>'
    statement = methodology.get("statement")
    if statement:
        body += f"<p>{t('method.statement') if statement == STATEMENT_EN else raw_en(statement)}</p>"
    rows = _coefficient_rows(methodology)
    if rows:
        body += f'<h3>{t("method.coefficients")}</h3>' + table(
            [t("common.metric"), t("common.value"), t("common.low"), t("common.high"), t("common.unit"), t("common.source")], rows
        )
    body += f'<p><strong>{t("method.units")}</strong>{colon()} {t("method.units.value")}</p>'
    excluded = methodology.get("excluded") or []
    items = [f"<li>{t('excluded.' + item) if 'excluded.' + str(item) in PAIRS else raw_en(item)}</li>" for item in excluded]
    if methodology.get("embodied"):
        embodied = str(methodology["embodied"])
        value = t("method.embodied.value") if embodied.startswith("excluded; deviation") else raw_en(embodied)
        items.append(f"<li>{t('method.embodied')}{colon()} {value}</li>")
    if items:
        body += f'<h3>{t("method.excluded")}</h3><ul>' + "".join(items) + "</ul>"
    observers = (report.get("run") or {}).get("observers") or manifest.get("observers") or {}
    rows = [[t(f"method.observer.{name}"), status(observers.get(name) or "skipped")] for name in OBSERVERS]
    body += f'<h3>{t("method.observers")}</h3>' + table([t("method.observers"), t("common.status")], rows)
    microcks = report.get("microcks") or {}
    if microcks:
        facts = [
            (t("method.microcks"), status(microcks.get("cross_check") or "skipped")),
            (t("method.microcks.instance"), esc(microcks.get("instance") or "—")),
            (t("method.microcks.version"), esc(microcks.get("version") or "—")),
        ]
        body += f'<h3>{t("method.microcks")}</h3><dl class="facts">' + "".join(
            f"<div><dt>{a}</dt><dd>{b}</dd></div>" for a, b in facts
        ) + "</dl>"
        details = microcks.get("cross_check_details") or {}
        rows = []
        for journey_id, dependencies in sorted(details.items()):
            if not isinstance(dependencies, Mapping):
                continue
            for name, item in sorted(dependencies.items()):
                if isinstance(item, Mapping):
                    rows.append([esc(journey_id), code(name), num(item.get("observed")), num(item.get("microcks")), status(item.get("status"))])
        if rows:
            body += table(
                [t("endpoints.col.journey"), t("method.microcks.col.dependency"), t("method.microcks.col.observed"),
                 t("method.microcks.col.counted"), t("common.status")],
                rows,
            )
    tool = report.get("tool") or manifest.get("tool") or {}
    versions = [
        [t("method.tool"), esc(f"{tool.get('name', 'greenapi')} {tool.get('version', '')}".strip())],
        [t("method.schema"), code(report.get("schema"))],
    ]
    for name, image in sorted((manifest.get("images") or {}).items()):
        shown = image if isinstance(image, str) else " ".join(f"{k}={v}" for k, v in sorted(image.items()) if v)
        versions.append([t("method.image", name=name), code(shown)])
    agent = manifest.get("java_agent")
    if agent:
        shown = agent if isinstance(agent, str) else " ".join(f"{k}={v}" for k, v in sorted(agent.items()) if v)
        versions.append([t("method.java_agent"), code(shown)])
    body += f'<h3>{t("method.versions")}</h3>' + table([t("common.metric"), t("common.value")], versions)
    attribution = report.get("attribution") or {}
    lines = []
    agsr = attribution.get("apigreenscore") or {}
    if agsr:
        lines.append(
            f'<li><span lang="en">{esc(agsr.get("credit"))}</span> — {esc(agsr.get("licence"))} — {code(agsr.get("url"))}</li>'
        )
    creedengo = attribution.get("creedengo") or {}
    if creedengo:
        lines.append(f'<li><span lang="en">Creedengo rules specifications</span> — {esc(creedengo.get("licence"))} — {code(creedengo.get("url"))}</li>')
    if lines:
        body += f'<h3>{t("method.attribution")}</h3><ul>' + "".join(lines) + "</ul>"
    return section("methodology", t("view.methodology"), body)


# -- document -----------------------------------------------------------------
def _palette_css() -> str:
    return "\n".join(f"  --{name}: {value};" for name, value in PALETTE.items())


def _embed(data: Any) -> str:
    return json.dumps(data, ensure_ascii=True, sort_keys=True).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _template() -> str:
    return resources.files("greenapi.resources").joinpath(TEMPLATE_NAME).read_text(encoding="utf-8")


def manifest_extract(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """The parts of ``run.json`` the dashboard embeds (no configuration, no local paths)."""

    stages = {
        name: {key: value for key, value in stage.items() if key in ("status", "message", "duration_s")}
        for name, stage in (manifest.get("stages") or {}).items()
    }
    return {
        "run": {key: value for key, value in (manifest.get("run") or {}).items()},
        "stages": stages,
        "observers": manifest.get("observers") or {},
        "images": manifest.get("images") or {},
        "java_agent": manifest.get("java_agent"),
        "tool": manifest.get("tool") or {},
        "fallback": manifest.get("fallback"),
        "exit_code": manifest.get("exit_code"),
    }


def render_dashboard(
    report: Mapping[str, Any],
    manifest: Mapping[str, Any] | None = None,
    *,
    lang: str = "fr",
    project: str | None = None,
    arazzo_texts: Mapping[str, str] | None = None,
) -> str:
    """The complete HTML document."""

    lang = normalise_lang(lang)
    manifest = manifest_extract(manifest or {})
    arazzo_texts = arazzo_texts or {}
    journeys = report.get("journeys") or []
    body = (
        f'<a class="skip" href="#main">{t("doc.skip")}</a>'
        + _header(report, manifest, project)
        + _banners(report)
        + _nav(report, lang)
        + '<main id="main" tabindex="-1">'
        + _verdict(report, manifest)
        + _endpoints(report)
        + "".join(_journey(journey, arazzo_texts) for journey in journeys)
        + (f'<section class="card"><p>{t("journey.none")}</p></section>' if not journeys else "")
        + _adr(report)
        + _methodology(report, manifest)
        + "</main>"
        + f'<footer class="page-footer"><p>{t("doc.generated", version=(report.get("tool") or {}).get("version", ""))}</p>'
        + f'<p class="muted">{t("doc.data_note")}</p></footer>'
    )
    run_id = str((report.get("run") or {}).get("id") or "")
    values = {
        "LANG": lang,
        "TITLE": esc(f"{TEXTS[lang]['doc.title']} — {run_id}"),
        "RUN_ID": esc(run_id),
        "PALETTE": _palette_css(),
        "BODY": body,
        "I18N_JSON": _embed({lang_name: {"doc.title": TEXTS[lang_name]["doc.title"], "doc.nav": TEXTS[lang_name]["doc.nav"]} for lang_name in LANGS}),
        "REPORT_JSON": _embed(report),
        "RUN_JSON": _embed(manifest),
    }
    return re.sub(r"__([A-Z0-9]+(?:_[A-Z0-9]+)*)__", lambda match: values.get(match.group(1), match.group(0)), _template())


def dictionary() -> dict[str, dict[str, str]]:
    """The full dictionary, for tests and translators."""

    return {lang: dict(TEXTS[lang]) for lang in LANGS}
