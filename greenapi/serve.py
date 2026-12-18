"""Run history server (P09-T03): ``greenapi serve``.

A read-only stdlib HTTP server over ``reports/greenapi/``, bound to 127.0.0.1
by default (NFR-008). The history page lists the runs of ``index.json`` with
their verdicts, opens each dashboard and compares two runs with the P07-T04
``comparison`` object (baseline against current, and simulated against
measured when the first run carries a simulation). The page polls
``index.json``, so a new run appears without a restart. Only GET and HEAD are
answered; paths outside the reports root are refused.
"""

from __future__ import annotations

import json
import mimetypes
import re
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import parse_qs, unquote, urlsplit

from greenapi.analysis.compare import compare_reports
from greenapi.dashboard import (
    PALETTE,
    _embed,
    code,
    esc,
    num,
    section,
    signed,
    slug,
    status,
    t,
    table,
    when,
)
from greenapi.i18n import LANGS, PAIRS, TEXTS, normalise_lang

LOOPBACK = ("127.0.0.1", "::1", "localhost")
RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".json": "application/json",
    ".har": "application/json",
    ".md": "text/markdown; charset=utf-8",
    ".yaml": "text/plain; charset=utf-8",
    ".yml": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".log": "text/plain; charset=utf-8",
    ".svg": "image/svg+xml",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".png": "image/png",
}
PAGE_CSP = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; form-action 'self'; base-uri 'none'"
FILE_CSP = "default-src 'self' 'unsafe-inline' data: blob:; connect-src 'self'; base-uri 'none'"
METRICS = ("external_calls", "internal_calls", "db_calls", "fan_out", "wire_bytes", "decoded_bytes", "latency_ms", "exclusive_ms")


class PathRefused(Exception):
    pass


def is_loopback(bind: str) -> bool:
    return bind in LOOPBACK or bind.startswith("127.")


def read_index(root: Path) -> dict[str, Any]:
    try:
        index = json.loads((root / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema": "greenapi.run-index/v1", "runs": []}
    if not isinstance(index.get("runs"), list):
        index["runs"] = []
    return index


def resolve_inside(root: Path, relative: str) -> Path:
    """The file for a URL path below ``root``; anything outside is refused."""

    root = root.resolve()
    parts = [part for part in unquote(relative).replace("\\", "/").split("/") if part not in ("", ".")]
    if any(part == ".." or part.startswith(".") for part in parts):
        raise PathRefused(relative)
    candidate = root.joinpath(*parts).resolve() if parts else root
    if candidate != root and root not in candidate.parents:
        raise PathRefused(relative)
    return candidate


def load_run_report(root: Path, run_id: str) -> dict[str, Any] | None:
    if not RUN_ID.match(run_id or ""):
        return None
    try:
        path = resolve_inside(root, f"runs/{run_id}/journeys-report.json")
    except PathRefused:
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _shared_style() -> str:
    template = resources.files("greenapi.resources").joinpath("dashboard.template.html").read_text(encoding="utf-8")
    style = template[template.index("<style>") : template.index("</style>") + len("</style>")]
    palette = "\n".join(f"  --{name}: {value};" for name, value in PALETTE.items())
    return style.replace("__PALETTE__", palette)


_TOGGLE = """<script>
(function () {
  "use strict";
  var root = document.documentElement;
  var dict = JSON.parse(document.getElementById("greenapi-i18n").textContent);
  var toggle = document.getElementById("lang-toggle");
  if (toggle) {
    toggle.addEventListener("click", function () {
      var lang = root.getAttribute("data-lang") === "fr" ? "en" : "fr";
      root.setAttribute("data-lang", lang);
      root.setAttribute("lang", lang);
      document.title = dict[lang];
    });
  }
  var known = root.getAttribute("data-runs");
  if (known !== null && window.fetch) {
    setInterval(function () {
      fetch("index.json", { cache: "no-store" }).then(function (r) { return r.json(); }).then(function (index) {
        var ids = (index.runs || []).map(function (run) { return run.id + ":" + (run.exit_code === undefined ? "" : run.exit_code); }).join(",");
        if (ids !== known) { window.location.reload(); }
      }).catch(function () {});
    }, POLL_MS);
  }
})();
</script>"""


def _page(title_key: str, body: str, lang: str, *, runs_key: str | None = None, poll_ms: int = 5000, **title_params: Any) -> str:
    lang = normalise_lang(lang)
    titles = {name: TEXTS[name][title_key].format(**title_params) for name in LANGS}
    button = (
        '<button type="button" id="lang-toggle" class="lang-toggle">'
        '<span class="t-fr" lang="en">English</span><span class="t-en" lang="fr">Français</span>'
        f'<span class="visually-hidden">{t("doc.lang_switch")}</span></button>'
    )
    runs_attr = f' data-runs="{esc(runs_key)}"' if runs_key is not None else ""
    return (
        f'<!DOCTYPE html>\n<html lang="{lang}" data-lang="{lang}"{runs_attr}><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{esc(titles[lang])}</title>{_shared_style()}</head><body>"
        f'<a class="skip" href="#main">{t("doc.skip")}</a>'
        f'<header class="page-header"><div class="title-row"><h1>{t(title_key, **title_params)}</h1>{button}</div></header>'
        f'<main id="main" tabindex="-1">{body}</main>'
        f'<script type="application/json" id="greenapi-i18n">{_embed(titles)}</script>'
        + _TOGGLE.replace("POLL_MS", str(int(poll_ms)))
        + "</body></html>"
    )


def _runs_key(runs: list[Mapping[str, Any]]) -> str:
    return ",".join(f"{item.get('id')}:{'' if item.get('exit_code') is None else item.get('exit_code')}" for item in runs)


def render_index_page(root: Path, lang: str = "fr", *, poll_ms: int = 5000) -> str:
    runs = [item for item in read_index(root).get("runs") or [] if isinstance(item, Mapping) and RUN_ID.match(str(item.get("id")))]
    ordered = list(reversed(runs))
    if not ordered:
        listing = f"<p>{t('serve.none')}</p>"
    else:
        rows = []
        for item in ordered:
            run_id = str(item["id"])
            if item.get("exit_code") is None:
                verdict = status("partial", key="serve.in_progress")
            else:
                verdict = status(str(item.get("status") or ("passed" if item.get("exit_code") == 0 else "failed")))
                verdict += f" {code(item.get('exit_code'))}"
            badges = ""
            if item.get("fallback"):
                badges += f' <span class="badge tone-warn">{t("serve.fallback")}</span>'
            if item.get("partial"):
                badges += f' <span class="badge tone-warn">{t("serve.partial")}</span>'
            journeys = ", ".join(
                f"{esc(j.get('id'))} {status(j.get('budget') or j.get('status') or 'unknown')}"
                for j in item.get("journeys") or []
                if isinstance(j, Mapping)
            ) or "—"
            dashboard = root / "runs" / run_id / "dashboard.html"
            link = (
                f'<a href="runs/{esc(run_id)}/dashboard.html">{t("serve.open", run=run_id)}</a>'
                if dashboard.is_file()
                else t("serve.no_dashboard")
            )
            rows.append([code(run_id) + badges, esc(item.get("profile")), when(item.get("timestamp")), verdict, journeys, link])
        listing = table(
            [t("serve.col.run"), t("serve.col.profile"), t("serve.col.date"), t("serve.col.verdict"), t("serve.col.journeys"), t("serve.col.dashboard")],
            rows,
        )
    options = "".join(f'<option value="{esc(item["id"])}">{esc(item["id"])}</option>' for item in ordered)
    default_b = ordered[0]["id"] if ordered else ""
    default_a = ordered[1]["id"] if len(ordered) > 1 else default_b
    compare = ""
    if len(ordered) >= 2:
        select_a = options.replace(f'value="{esc(default_a)}"', f'value="{esc(default_a)}" selected', 1)
        select_b = options.replace(f'value="{esc(default_b)}"', f'value="{esc(default_b)}" selected', 1)
        compare = (
            '<form method="get" action="compare" class="compare-form">'
            f'<p><label for="run-a">{t("serve.compare.a")}</label> <select id="run-a" name="a">{select_a}</select></p>'
            f'<p><label for="run-b">{t("serve.compare.b")}</label> <select id="run-b" name="b">{select_b}</select></p>'
            f'<p><button type="submit" class="download">{t("serve.compare.submit")}</button></p></form>'
        )
        compare = section("compare", t("serve.compare"), compare)
    body = section("runs", t("serve.runs"), f'<p class="muted">{t("serve.refresh_note")}</p>' + listing) + compare
    return _page("serve.title", body, lang, runs_key=_runs_key(runs), poll_ms=poll_ms)


def _change_row(label: str, change: Mapping[str, Any], unit: str | None = None) -> list[str]:
    delta = signed(change.get("delta"), unit_key=unit) if change.get("delta") is not None else "—"
    if change.get("pct") is not None:
        delta += " (" + signed(change["pct"], 1) + "\u00a0%)"
    return [label, num(change.get("a"), unit_key=unit), num(change.get("b"), unit_key=unit), delta]


def render_comparison_html(comparison: Mapping[str, Any]) -> str:
    parts = []
    journeys = comparison.get("journeys") or []
    if not any(item.get("presence") == "both" for item in journeys):
        parts.append(f"<p>{t('compare.none')}</p>")
    for journey in journeys:
        anchor = f"compare-{slug(journey['id'])}"
        if journey.get("presence") != "both":
            parts.append(section(anchor, t("view.journey", id=journey["id"]), f"<p>{t('compare.presence.' + journey['presence'])}</p>"))
            continue
        heads = [t("common.metric"), t("compare.col.a"), t("compare.col.b"), t("compare.col.delta")]
        units = {"wire_bytes": "unit.bytes", "decoded_bytes": "unit.bytes", "latency_ms": "unit.ms", "exclusive_ms": "unit.ms"}
        rows = [
            [t("common.status"), status(journey["status"].get("a")), status(journey["status"].get("b")), ""],
            [t("view.budget"), status(journey["budget"].get("a") or "not_configured"), status(journey["budget"].get("b") or "not_configured"), ""],
        ]
        rows += [_change_row(t(f"metric.{name}"), journey["metrics"][name], units.get(name)) for name in METRICS if name in journey["metrics"]]
        rows.append(_change_row(t("metric.energy_wh"), journey.get("energy_wh") or {}, "unit.wh"))
        body = table(heads, rows)
        dependencies = journey.get("dependencies") or []
        if dependencies:
            dep_rows = []
            for item in dependencies:
                dep_rows.append(_change_row(code(item["operation"]), item["calls"]))
            body += f"<h3>{t('compare.dependencies')}</h3>" + table(heads, dep_rows)
        signals = journey.get("signals") or {}
        for key in ("appeared", "disappeared", "persisting"):
            values = signals.get(key) or []
            if values:
                body += f"<h3>{t('compare.signals.' + key)}</h3><ul>" + "".join(f"<li>{code(v)}</li>" for v in values) + "</ul>"
        gap = journey.get("simulation_gap") or {}
        if gap:
            gap_rows = []
            for metric, item in gap.items():
                label = t("metric.calls") if metric == "calls" else t("metric.wire_bytes")
                unit = None if metric == "calls" else "unit.bytes"
                shown_gap = signed(item.get("gap_pct"), 1) + "\u00a0%" if item.get("gap_pct") is not None else "—"
                gap_rows.append([label, signed(item.get("simulated_delta"), unit_key=unit), signed(item.get("measured_delta"), unit_key=unit), shown_gap])
            body += (
                f"<h3>{t('compare.gap')} <span class=\"badge tone-info\">{t('simulation.label')}</span></h3>"
                f"<p class=\"muted\">{t('compare.gap.note')}</p>"
                + table([t("common.metric"), t("compare.gap.simulated"), t("compare.gap.measured"), t("compare.gap.gap")], gap_rows)
            )
        parts.append(section(anchor, t("view.journey", id=journey["id"]), body))
    return "".join(parts)


def render_compare_page(root: Path, run_a: str, run_b: str, lang: str = "fr") -> tuple[int, str]:
    report_a, report_b = load_run_report(root, run_a), load_run_report(root, run_b)
    back = f'<p><a href="./">{t("serve.back")}</a></p>'
    if report_a is None or report_b is None:
        return 404, _page("serve.title", back + f"<p>{t('compare.invalid')}</p>", lang)
    comparison = compare_reports(report_a, report_b)
    body = back + render_comparison_html(comparison)
    body += f'<script type="application/json" id="greenapi-comparison">{_embed(comparison)}</script>'
    return 200, _page("compare.title", body, lang, a=run_a, b=run_b)


class _Handler(BaseHTTPRequestHandler):
    server_version = "greenapi-serve"
    sys_version = ""

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - signature from the base class
        if getattr(self.server, "verbose", False):
            super().log_message(format, *args)

    def _send(self, code: int, body: bytes, content_type: str, *, csp: str = PAGE_CSP, head: bool = False) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", csp)
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def _text(self, code: int, message: str, head: bool = False) -> None:
        self._send(code, (message + "\n").encode("utf-8"), "text/plain; charset=utf-8", head=head)

    def do_HEAD(self) -> None:  # noqa: N802 - http.server naming
        self._dispatch(head=True)

    def do_GET(self) -> None:  # noqa: N802 - http.server naming
        self._dispatch(head=False)

    def _refuse_method(self) -> None:
        self.send_response(HTTPStatus.METHOD_NOT_ALLOWED)
        self.send_header("Allow", "GET, HEAD")
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_POST = do_PUT = do_DELETE = do_PATCH = _refuse_method  # type: ignore[assignment]  # noqa: N815

    def _dispatch(self, *, head: bool) -> None:
        root: Path = self.server.root  # type: ignore[attr-defined]
        lang: str = self.server.lang  # type: ignore[attr-defined]
        parts = urlsplit(self.path)
        query = parse_qs(parts.query)
        lang = normalise_lang((query.get("lang") or [lang])[0])
        path = parts.path
        if path in ("/", "/index.html"):
            page = render_index_page(root, lang, poll_ms=self.server.poll_ms)  # type: ignore[attr-defined]
            self._send(200, page.encode("utf-8"), "text/html; charset=utf-8", head=head)
            return
        if path == "/index.json":
            self._send(200, json.dumps(read_index(root)).encode("utf-8"), "application/json", head=head)
            return
        if path == "/compare":
            run_a, run_b = (query.get("a") or [""])[0], (query.get("b") or [""])[0]
            if (query.get("format") or [""])[0] == "json":
                report_a, report_b = load_run_report(root, run_a), load_run_report(root, run_b)
                if report_a is None or report_b is None:
                    self._text(404, "Unknown run.", head)
                    return
                self._send(200, json.dumps(compare_reports(report_a, report_b)).encode("utf-8"), "application/json", head=head)
                return
            code_value, page = render_compare_page(root, run_a, run_b, lang)
            self._send(code_value, page.encode("utf-8"), "text/html; charset=utf-8", head=head)
            return
        if not path.startswith("/runs/"):
            self._text(404, "Not found.", head)
            return
        try:
            target = resolve_inside(root, path.lstrip("/"))
        except PathRefused:
            self._text(403, "Refused: the path is outside the reports folder.", head)
            return
        if target.is_dir():
            target = target / "dashboard.html"
        if not target.is_file():
            self._text(404, "Not found.", head)
            return
        content_type = CONTENT_TYPES.get(target.suffix.lower()) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self._send(200, target.read_bytes(), content_type, csp=FILE_CSP, head=head)


class HistoryServer:
    """``greenapi serve``: start, then ``serve_forever`` or ``stop``."""

    def __init__(self, root: Path | str, *, bind: str = "127.0.0.1", port: int = 8000, lang: str = "fr", poll_ms: int = 5000, verbose: bool = False) -> None:
        self.root = Path(root).expanduser().resolve()
        self.bind = bind
        self.port = port
        self.lang = normalise_lang(lang)
        self.poll_ms = poll_ms
        self.verbose = verbose
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        host = f"[{self.bind}]" if ":" in self.bind else self.bind
        return f"http://{host}:{self.port}/"

    def _make(self) -> ThreadingHTTPServer:
        server = ThreadingHTTPServer((self.bind, self.port), _Handler)
        server.daemon_threads = True
        server.root = self.root  # type: ignore[attr-defined]
        server.lang = self.lang  # type: ignore[attr-defined]
        server.poll_ms = self.poll_ms  # type: ignore[attr-defined]
        server.verbose = self.verbose  # type: ignore[attr-defined]
        self.port = server.server_address[1]
        return server

    def start(self) -> "HistoryServer":
        self._server = self._make()
        self._thread = threading.Thread(target=self._server.serve_forever, name="greenapi-serve", daemon=True)
        self._thread.start()
        return self

    def serve_forever(self) -> None:
        self._server = self._make()
        try:
            self._server.serve_forever()
        finally:
            self._server.server_close()

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)


def warning_for(bind: str) -> str | None:
    if is_loopback(bind):
        return None
    return (
        f"Warning: serving on {bind}, not on the loopback interface: anyone who can reach this address can read "
        "the run reports (NFR-008). Use the default 127.0.0.1 unless you need this."
    )


def known_text_keys() -> set[str]:
    return {key for key in PAIRS if key.startswith(("serve.", "compare."))}
