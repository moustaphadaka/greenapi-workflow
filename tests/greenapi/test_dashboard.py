"""Dashboard and summary (P09-T01, P09-T02): views, labels, languages, offline, accessibility."""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

from greenapi.dashboard import PALETTE, TEXT_PAIRS, highlight_arazzo, render_dashboard
from greenapi.i18n import LANGS, PAIRS, TEXTS, format_number
from greenapi.plugins import Registry
from greenapi.render import load_context, register_renderers, render_run
from greenapi.summary import render_summary
from tests.greenapi.goldens import check_text

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "dashboard" / "run"
VIEWS = (
    "verdict",
    "endpoints",
    "journey-getQuote",
    "journey-getQuote-metrics",
    "journey-getQuote-footprint",
    "journey-getQuote-calltree",
    "journey-getQuote-signals",
    "journey-getQuote-arazzo",
    "journey-getQuote-simulation",
    "journey-getQuote-budget",
    "adr",
    "methodology",
)
VOID = {"meta", "link", "br", "wbr", "img", "input", "hr", "col", "area", "base", "embed", "source", "track"}
INTERACTIVE = {"a", "button", "summary", "input", "select", "textarea"}
BLOCKS = {
    "p", "div", "li", "dt", "dd", "td", "th", "tr", "h1", "h2", "h3", "h4", "summary", "section", "article",
    "table", "ul", "ol", "dl", "pre", "nav", "header", "footer", "details", "caption",
}


class Node:
    def __init__(self, tag: str, attrs: dict[str, str | None], parent: "Node | None") -> None:
        self.tag, self.attrs, self.parent = tag, attrs, parent
        self.children: list["Node | str"] = []

    @property
    def classes(self) -> set[str]:
        return set((self.attrs.get("class") or "").split())

    def ancestors(self):
        node = self.parent
        while node is not None:
            yield node
            node = node.parent

    def text(self, lang: str | None = None, *, hidden: bool = True) -> str:
        parts = []
        for child in self.children:
            if isinstance(child, str):
                parts.append(child)
                continue
            if child.tag in ("script", "style"):
                continue
            if lang and f"t-{'en' if lang == 'fr' else 'fr'}" in child.classes:
                continue
            if not hidden and ("visually-hidden" in child.classes or child.attrs.get("aria-hidden") == "true"):
                continue
            inner = child.text(lang, hidden=hidden)
            parts.append(f" {inner} " if child.tag in BLOCKS else inner)
        return "".join(parts)

    def walk(self):
        for child in self.children:
            if isinstance(child, Node):
                yield child
                yield from child.walk()


class TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {}, None)
        self.current = self.root

    def handle_starttag(self, tag, attrs):
        node = Node(tag, dict(attrs), self.current)
        self.current.children.append(node)
        if tag not in VOID:
            self.current = node

    def handle_startendtag(self, tag, attrs):
        self.current.children.append(Node(tag, dict(attrs), self.current))

    def handle_endtag(self, tag):
        node = self.current
        while node is not None and node.tag != tag:
            node = node.parent
        if node is not None and node.parent is not None:
            self.current = node.parent

    def handle_data(self, data):
        self.current.children.append(data)


def parse(document: str) -> Node:
    builder = TreeBuilder()
    builder.feed(document)
    return builder.root


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def luminance(colour: str) -> float:
    channels = [int(colour[i : i + 2], 16) / 255.0 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


class DashboardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.run_dir = Path(self.temporary.name) / "run"
        shutil.copytree(FIXTURE, self.run_dir)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def report(self) -> dict:
        return json.loads((self.run_dir / "journeys-report.json").read_text(encoding="utf-8"))

    def write_report(self, report: dict) -> None:
        (self.run_dir / "journeys-report.json").write_text(json.dumps(report), encoding="utf-8")

    def render(self, lang: str = "fr") -> tuple[str, Node]:
        path = render_run(self.run_dir, lang=lang)
        self.assertEqual(path, self.run_dir / "dashboard.html")
        document = path.read_text(encoding="utf-8")
        return document, parse(document)

    def sections(self, tree: Node) -> dict[str, Node]:
        return {node.attrs["id"]: node for node in tree.walk() if node.tag == "section" and node.attrs.get("id")}

    # -- P09-T01 ---------------------------------------------------------------
    def test_views_come_in_the_promised_order(self) -> None:
        document, tree = self.render()
        sections = self.sections(tree)
        for view in VIEWS:
            self.assertIn(view, sections, view)
        positions = [document.index(f'id="{view}"') for view in VIEWS]
        self.assertEqual(positions, sorted(positions))

    def test_snapshot_of_each_view_in_both_languages(self) -> None:
        _document, tree = self.render()
        sections = self.sections(tree)
        for view in VIEWS:
            node = sections[view]
            if view == "journey-getQuote":
                # the journey section holds the sub-views: snapshot its heading only
                heading = next(child for child in node.walk() if child.tag == "h2")
                node = heading
            for lang in LANGS:
                with self.subTest(view=view, lang=lang):
                    check_text(f"dashboard/{view}.{lang}.txt", squash(node.text(lang, hidden=False)) + "\n")

    def test_verdict_endpoints_and_journey_content(self) -> None:
        document, tree = self.render()
        sections = self.sections(tree)
        verdict = squash(sections["verdict"].text("en"))
        self.assertIn("failed", verdict)
        self.assertIn("Exit code 3", verdict)
        self.assertIn("budget, regression or failed journey", verdict)
        endpoints = squash(sections["endpoints"].text("fr"))
        self.assertIn("Score saison 1", endpoints)
        self.assertIn("57 / 123", endpoints)
        self.assertIn('href="endpoints/index.html"', document)
        signals = squash(sections["journey-getQuote-signals"].text("en"))
        self.assertIn("Choose the correct API based on use case", signals)
        self.assertIn("analyzer extension", signals)
        self.assertIn("Optimize queries to limit the information returned to - what is strictly necessary", signals)
        self.assertIn("API-Green-Score/APIGreenScore (CC BY-NC-ND 4.0)", signals)
        methodology = squash(sections["methodology"].text("en"))
        self.assertIn("still a draft, not endorsed", methodology)
        self.assertIn('The "API Green Score Repository (AGSR)" is published by the API Thinking Collective', methodology)
        footprint = squash(sections["journey-getQuote-footprint"].text("en"))
        self.assertRegex(footprint, r"Energy .*Wh .*–")
        calltree = squash(sections["journey-getQuote-calltree"].text("en"))
        self.assertIn("×3", calltree)
        self.assertIn("correlated by traceparent", calltree)

    def test_every_endpoint_green_but_journey_not_headline(self) -> None:
        report = self.report()
        for item in report["endpoints"]["endpoints"]:
            item["green"] = True
        self.write_report(report)
        _document, tree = self.render()
        text = squash(self.sections(tree)["endpoints"].text("en"))
        self.assertIn("Every endpoint is green, the journey is not.", text)
        report["journeys"][0]["budget"]["status"] = "passed"
        self.write_report(report)
        _document, tree = self.render()
        self.assertNotIn("the journey is not", squash(self.sections(tree)["endpoints"].text("en")))

    def test_fallback_and_partial_banners(self) -> None:
        document, _tree = self.render()
        self.assertNotIn('class="banner"', document)
        report = self.report()
        report["run"]["fallback"] = True
        report["run"]["partial"] = True
        self.write_report(report)
        document, tree = self.render()
        banners = [node for node in tree.walk() if "banner" in node.classes]
        self.assertEqual(len(banners), 2)
        self.assertIn("Rapport pré-généré", banners[0].text("fr"))
        self.assertIn("Pre-generated report", banners[0].text("en"))
        self.assertIn("Observation incomplète", banners[1].text("fr"))
        self.assertIn("Incomplete observation", banners[1].text("en"))

    def test_simulation_and_projected_budget_labels(self) -> None:
        _document, tree = self.render()
        simulation = self.sections(tree)["journey-getQuote-simulation"]
        self.assertIn("simulé sur les mocks", simulation.text("fr"))
        self.assertIn("simulated on mocks", simulation.text("en"))
        self.assertIn("projeté à partir de la simulation", simulation.text("fr"))
        self.assertIn("projected from simulation", simulation.text("en"))
        self.assertIn("would pass", simulation.text("en"))
        self.assertIn("orchestrator CPU", simulation.text("en"))
        self.assertIn("CPU de l'orchestrateur", simulation.text("fr"))

    def test_generated_arazzo_is_read_only_highlighted_and_downloadable(self) -> None:
        document, tree = self.render()
        arazzo = self.sections(tree)["journey-getQuote-arazzo"]
        marks = [node.text() for node in arazzo.walk() if node.tag == "mark"]
        self.assertIn("$steps.createDevis.outputs.id", marks)
        self.assertIn("$inputs.clientId", marks)
        buttons = [node for node in arazzo.walk() if node.tag == "button"]
        self.assertEqual(buttons[0].attrs["data-filename"], "getQuote.arazzo.yaml")
        self.assertNotIn("<textarea", document)
        self.assertNotIn("contenteditable", document)
        self.assertEqual(highlight_arazzo("value: $inputs.a <b>"), 'value: <mark class="expr">$inputs.a</mark> &lt;b&gt;')

    def test_no_masked_or_captured_value_and_no_configuration(self) -> None:
        secret = "s3cr3t-token-value"
        (self.run_dir / "arazzo" / "getQuote.inputs.yaml").write_text(f"token: {secret}\n", encoding="utf-8")
        (self.run_dir / "recordings").mkdir()
        (self.run_dir / "recordings" / "getQuote.record.har").write_text(
            json.dumps({"log": {"entries": [{"request": {"headers": [{"name": "Authorization", "value": f"Bearer {secret}"}]}}]}}),
            encoding="utf-8",
        )
        manifest = json.loads((self.run_dir / "run.json").read_text(encoding="utf-8"))
        manifest["config"]["target"] = {"auth": {"bearer_env": "DEMO_TOKEN"}, "url": "http://127.0.0.1:8095"}
        (self.run_dir / "run.json").write_text(json.dumps(manifest), encoding="utf-8")
        document, _tree = self.render()
        summary = (self.run_dir / "summary.md").read_text(encoding="utf-8")
        for output in (document, summary):
            self.assertNotIn(secret, output)
            self.assertNotIn("Bearer", output)
            self.assertNotIn("DEMO_TOKEN", output)
        embedded = re.search(r'<script type="application/json" id="greenapi-run">(.*?)</script>', document, re.S).group(1)
        self.assertNotIn("config", json.loads(embedded))

    def test_report_data_is_embedded_and_parseable(self) -> None:
        document, _tree = self.render()
        embedded = re.search(r'<script type="application/json" id="greenapi-report">(.*?)</script>', document, re.S).group(1)
        self.assertEqual(json.loads(embedded), self.report())
        self.assertNotIn("</", embedded)

    def test_plugin_renderers_run_after_the_built_ins(self) -> None:
        registry = Registry()
        register_renderers(registry)
        seen = []

        class Extra:
            def render(self, context):
                seen.append(context.lang)
                path = context.run_dir / "extra.txt"
                path.write_text(context.report["run"]["id"], encoding="utf-8")
                return path

        class Broken:
            def render(self, context):
                raise RuntimeError("boom")

        registry.register("renderer", "extra", Extra(), origin="plugin:test")
        registry.register("renderer", "broken", Broken(), origin="plugin:test")
        path = render_run(self.run_dir, lang="en", registry=registry)
        self.assertEqual(path, self.run_dir / "dashboard.html")
        self.assertEqual(seen, ["en"])
        self.assertTrue((self.run_dir / "extra.txt").is_file())

    # -- P09-T02 ---------------------------------------------------------------
    def test_both_languages_complete(self) -> None:
        self.assertEqual(set(TEXTS["fr"]), set(TEXTS["en"]))
        for key, (fr, en) in PAIRS.items():
            self.assertTrue(fr.strip() and en.strip(), key)
            self.assertEqual(set(re.findall(r"{(\w+)}", fr)), set(re.findall(r"{(\w+)}", en)), key)
        document, tree = self.render()
        used = {node.attrs["data-k"] for node in tree.walk() if node.attrs.get("data-k")}
        self.assertTrue(used)
        self.assertLessEqual(used, set(PAIRS))
        for node in tree.walk():
            if "t-fr" in node.classes:
                self.assertEqual(node.attrs.get("lang"), "fr" if node.attrs.get("data-k") else node.attrs.get("lang"))
        dictionary = json.loads(re.search(r'id="greenapi-i18n">(.*?)</script>', document, re.S).group(1))
        self.assertEqual(set(dictionary), set(LANGS))
        self.assertEqual(set(dictionary["fr"]), set(dictionary["en"]))

    def test_default_language_and_locale_numbers(self) -> None:
        document, _tree = self.render("fr")
        self.assertIn('<html lang="fr" data-lang="fr"', document)
        document, _tree = self.render("en")
        self.assertIn('<html lang="en" data-lang="en"', document)
        self.assertEqual(format_number(208045, "fr"), "208\u202f045")
        self.assertEqual(format_number(208045, "en"), "208,045")
        self.assertEqual(format_number(1.4, "fr"), "1,40")
        self.assertEqual(format_number(0.01247, "en"), "0.0125")

    def test_no_external_resource(self) -> None:
        document, tree = self.render()
        for node in tree.walk():
            self.assertNotIn(node.tag, ("link", "img", "iframe", "object", "embed", "audio", "video"), node.tag)
            if node.tag == "script":
                self.assertNotIn("src", node.attrs)
            for name, value in node.attrs.items():
                value = (value or "").strip().lower()
                self.assertFalse(value.startswith(("http:", "https:", "//")), f"{node.tag} {name}={value}")
        styles = "".join(node.text() for node in tree.walk() if node.tag == "style")
        self.assertNotIn("url(", styles)
        self.assertNotIn("@import", styles)
        self.assertNotIn("html2canvas", document)

    def test_keyboard_order_and_visible_labels(self) -> None:
        _document, tree = self.render()
        interactive = [
            node for node in tree.walk()
            if node.tag in INTERACTIVE and (node.tag != "a" or node.attrs.get("href")) or "tabindex" in node.attrs
        ]
        self.assertGreater(len(interactive), 10)
        for node in interactive:
            tabindex = node.attrs.get("tabindex")
            if tabindex is not None:
                self.assertLessEqual(int(tabindex), 0, node.tag)
                if node.tag == "main":
                    continue
            for ancestor in node.ancestors():
                self.assertFalse({"t-fr", "t-en"} & ancestor.classes, f"{node.tag} hidden in one language")
            for lang in LANGS:
                label = squash(node.text(lang, hidden=False)) or (node.attrs.get("aria-label") or "")
                self.assertTrue(label, f"{node.tag} {node.attrs} has no visible label in {lang}")
        toggle = next(node for node in interactive if node.attrs.get("id") == "lang-toggle")
        self.assertEqual(toggle.tag, "button")
        self.assertEqual(squash(toggle.text("fr", hidden=False)), "English")
        self.assertEqual(squash(toggle.text("en", hidden=False)), "Français")

    def test_status_icons_are_paired_with_text(self) -> None:
        _document, tree = self.render()
        icons = [node for node in tree.walk() if "icon" in node.classes]
        self.assertGreater(len(icons), 10)
        for icon in icons:
            self.assertEqual(icon.attrs.get("aria-hidden"), "true")
            holder = icon.parent
            self.assertTrue({"status", "banner"} & holder.classes, holder.classes)
            for lang in LANGS:
                rest = squash(holder.text(lang, hidden=False))
                self.assertTrue(rest, f"icon without text in {lang}")

    def test_palette_contrast_meets_wcag_aa(self) -> None:
        for foreground, background in TEXT_PAIRS:
            ratio = contrast(PALETTE[foreground], PALETTE[background])
            self.assertGreaterEqual(ratio, 4.5, f"{foreground} on {background}: {ratio:.2f}")
        document, _tree = self.render()
        for name, value in PALETTE.items():
            self.assertIn(f"--{name}: {value};", document)
        for tone in ("pass", "fail", "warn", "skip", "info"):
            self.assertIn((f"{tone}-text", f"{tone}-bg"), TEXT_PAIRS)

    def test_print_stylesheet_keeps_the_essentials(self) -> None:
        document, _tree = self.render()
        print_css = document[document.index("@media print") :]
        self.assertIn(".toc", print_css)
        self.assertIn("break-inside: avoid", print_css)
        self.assertIn("beforeprint", document)


class SummaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.context = load_context(FIXTURE)

    def test_summary_in_french_and_english(self) -> None:
        french = render_summary(self.context.report, self.context.manifest, lang="fr", project="quote-orchestrator")
        english = render_summary(self.context.report, self.context.manifest, lang="en", project="quote-orchestrator")
        self.assertIn("## Verdict", french)
        self.assertIn("Code de sortie 3", french)
        self.assertIn("simulé sur les mocks", french)
        self.assertIn("projeté à partir de la simulation", french)
        self.assertIn("Exit code 3", english)
        self.assertIn("simulated on mocks", english)
        self.assertIn("“Choose the correct API based on use case”", english)
        self.assertIn("analyzer extension", english)
        self.assertIn("still a draft, not endorsed", english)
        self.assertIn('The "API Green Score Repository (AGSR)" is published by the API Thinking Collective', english)
        check_text("dashboard/summary.en.md", english)
        check_text("dashboard/summary.fr.md", french)

    def test_fallback_and_partial_banners_in_summary(self) -> None:
        report = json.loads(json.dumps(self.context.report))
        report["run"]["fallback"] = True
        report["run"]["partial"] = True
        english = render_summary(report, self.context.manifest, lang="en")
        self.assertIn("Pre-generated report", english)
        self.assertIn("Incomplete observation", english)


if __name__ == "__main__":
    unittest.main()
