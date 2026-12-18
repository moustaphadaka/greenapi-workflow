"""Configuration reference pages, generated from the JSON Schema (P12-T02, NFR-016).

    python -m greenapi.docgen --check    exit 1 when a committed page is stale
    python -m greenapi.docgen --write    rewrite the pages

Types, allowed values and limits come from ``greenapi.schema.json``, defaults
from ``greenapi.config.DEFAULTS`` and the profiles from
``greenapi.config.PROFILES``; this module only adds a description of each key
in French and in English. A key of the schema without its two descriptions
fails ``--check`` (and the test suite), so no key goes undocumented.
"""

from __future__ import annotations

import argparse
import json
import sys
from importlib.resources import files
from pathlib import Path
from typing import Any, Iterator

from greenapi.config import DEFAULTS, ENV_PREFIX, PROFILES

ROOT = Path(__file__).resolve().parent.parent
PAGES = {
    "fr": Path("docs/greenapi/configuration.md"),
    "en": Path("docs/international/greenapi/configuration.md"),
}

# key -> (français, English)
DESCRIPTIONS: dict[str, tuple[str, str]] = {
    "version": ("Version du format de ce fichier ; seule la version 1 existe.", "Format version of this file; only version 1 exists."),
    "profile": ("Profil appliqué par défaut (voir la page des profils) ; `--profile` le remplace.", "Profile applied by default (see the profiles page); `--profile` overrides it."),
    "project": ("Le projet observé.", "The observed project."),
    "project.name": ("Nom affiché dans les rapports et le tableau de bord.", "Name shown in the reports and the dashboard."),
    "target": ("L'API observée : celle qui orchestre le parcours.", "The observed API: the one that orchestrates the journey."),
    "target.url": ("URL de base de la cible. Son hôte doit figurer dans `safety.allow_hosts`.", "Base URL of the target. Its host must be listed in `safety.allow_hosts`."),
    "target.openapi": ("Contrat OpenAPI de la cible (chemin ou URL) : gabarits de chemins, analyse saison 1, génération Arazzo.", "OpenAPI contract of the target (path or URL): path templates, season-1 analysis, Arazzo generation."),
    "target.java_agent": ("Attache l'agent Java OpenTelemetry au démarrage de la cible (`JAVA_TOOL_OPTIONS`), pour l'arbre d'appels internes.", "Attaches the OpenTelemetry Java agent when the target starts (`JAVA_TOOL_OPTIONS`), for the internal call tree."),
    "target.auth": ("Authentification envers la cible.", "Authentication towards the target."),
    "target.auth.bearer_env": ("Nom de la variable d'environnement qui contient un jeton bearer ; le jeton n'est jamais écrit ni passé en ligne de commande.", "Name of the environment variable holding a bearer token; the token is never written nor passed on a command line."),
    "target.start": ("Démarrage de la cible par greenapi ; sans commande, la cible doit déjà tourner.", "How greenapi starts the target; without a command, the target must already be running."),
    "target.start.command": ("Commande de démarrage (exécutée telle quelle : à relire comme du code).", "Start command (run as written: review it like code)."),
    "target.start.env": ("Variables d'environnement ajoutées au processus de la cible (nom → valeur).", "Environment variables added to the target's process (name → value)."),
    "target.start.health": ("Chemin interrogé jusqu'à une réponse 2xx avant d'enregistrer.", "Path polled until it answers 2xx before recording."),
    "target.start.timeout_s": ("Délai maximal de démarrage, en secondes.", "Start-up timeout, in seconds."),
    "dependencies": ("Les API appelées par la cible.", "The APIs the target calls."),
    "dependencies[].name": ("Nom court de la dépendance (route du proxy, service Microcks).", "Short name of the dependency (proxy route, Microcks service)."),
    "dependencies[].contract": ("Contrat OpenAPI de la dépendance, importé dans Microcks en mode `mock`.", "OpenAPI contract of the dependency, imported into Microcks in `mock` mode."),
    "dependencies[].mode": ("`mock` : servie par Microcks ; `real` : l'API réelle à `url` (hôte autorisé dans `safety.allow_hosts`).", "`mock`: served by Microcks; `real`: the real API at `url` (host allowed by `safety.allow_hosts`)."),
    "dependencies[].url": ("URL réelle de la dépendance (mode `real`).", "Real URL of the dependency (`real` mode)."),
    "dependencies[].env": ("Variable d'environnement par laquelle la cible lit l'URL de base de cette dépendance ; greenapi la redirige vers le proxy d'enregistrement.", "Environment variable through which the target reads this dependency's base URL; greenapi points it at the recording proxy."),
    "journeys": ("Les parcours métier mesurés.", "The measured business journeys."),
    "journeys[].id": ("Identifiant du parcours (rapports, budgets, `x-greenapi-journey`).", "Journey id (reports, budgets, `x-greenapi-journey`)."),
    "journeys[].arazzo": ("Workflow Arazzo existant ; sans lui, l'étape model le génère à partir du trafic.", "Existing Arazzo workflow; without one, the model stage generates it from the traffic."),
    "journeys[].inputs": ("Fichier YAML des entrées synthétiques du parcours.", "YAML file of the journey's synthetic inputs."),
    "journeys[].repeat": ("Nombre d'exécutions du parcours par étape replay (3 si absent).", "Number of journey runs per replay stage (3 when absent)."),
    "record": ("Comment le trafic du parcours est produit pendant l'enregistrement.", "How the journey's traffic is produced while recording."),
    "record.source": ("`auto` choisit `arazzo` si le parcours a un workflow, puis `command`, sinon `manual` ; `har` importe un fichier sans service vivant.", "`auto` picks `arazzo` when the journey has a workflow, then `command`, else `manual`; `har` imports a file without a live service."),
    "record.command": ("Commande qui joue le parcours (source `command`).", "Command that plays the journey (`command` source)."),
    "record.har": ("Fichier HAR importé (source `har`) ; seules la structure et des empreintes sont gardées.", "HAR file imported (`har` source); only structure and hashes are kept."),
    "record.timeout_s": ("Délai maximal de l'enregistrement, en secondes.", "Recording timeout, in seconds."),
    "stages": ("Étapes actives du pipeline, dans l'ordre fixe endpoints, record, mock, model, replay, analyze, simulate, gate.", "Active pipeline stages, in the fixed order endpoints, record, mock, model, replay, analyze, simulate, gate."),
    "stages.endpoints": ("Analyse saison 1 des endpoints (analyseur inchangé).", "Season-1 endpoint analysis (unchanged analyzer)."),
    "stages.record": ("Enregistrement du parcours à travers le proxy.", "Recording of the journey through the proxy."),
    "stages.mock": ("Import des contrats dans Microcks.", "Contract import into Microcks."),
    "stages.model": ("Génération ou chargement du workflow Arazzo.", "Generation or loading of the Arazzo workflow."),
    "stages.replay": ("Rejeu du workflow par le runner intégré, avec traces.", "Replay of the workflow by the built-in runner, with traces."),
    "stages.analyze": ("Assemblage, métriques, signaux et empreinte.", "Assembly, metrics, signals and footprint."),
    "stages.simulate": ("Plan optimisé rejoué sur un contrat amélioré servi par Microcks.", "Optimised plan replayed against an improved contract served by Microcks."),
    "stages.gate": ("Verdict des budgets de parcours et des régressions.", "Verdict of the journey budgets and regressions."),
    "endpoints": ("Réglages de l'étape endpoints (saison 1).", "Settings of the endpoints stage (season 1)."),
    "endpoints.min_score": ("Score saison 1 minimal ; en dessous, code de sortie 1. `null` : pas de seuil.", "Minimum season-1 score; below it, exit code 1. `null`: no threshold."),
    "endpoints.repeat": ("Mesures par endpoint (option `--repeat` de l'analyseur).", "Measurements per endpoint (the analyzer's `--repeat` option)."),
    "endpoints.spec_only": ("Analyse le contrat sans appeler l'API.", "Analyses the contract without calling the API."),
    "endpoints.adr_dir": ("Dossier des ADR vérifiés (code de sortie 2 sur un écart).", "Folder of the checked ADRs (exit code 2 on a deviation)."),
    "services": ("Services démarrés par greenapi : Microcks et le Collector OpenTelemetry.", "Services greenapi starts: Microcks and the OpenTelemetry Collector."),
    "services.runtime": ("Moteur de conteneurs : `auto` essaie Docker puis Podman.", "Container runtime: `auto` tries Docker, then Podman."),
    "services.microcks": ("Microcks, qui remplace les dépendances par des mocks.", "Microcks, which replaces the dependencies with mocks."),
    "services.microcks.mode": ("`auto` : un Microcks propre au run, supprimé ensuite ; `url` : une instance existante ; `off` : aucun.", "`auto`: a run-scoped Microcks, removed afterwards; `url`: an existing instance; `off`: none."),
    "services.microcks.url": ("URL de l'instance existante (mode `url`).", "URL of the existing instance (`url` mode)."),
    "services.microcks.allow_import_on_named": ("Autorise l'import de contrats dans une instance partagée (mode `url`).", "Allows importing contracts into a shared instance (`url` mode)."),
    "services.microcks.flush_delay_s": ("Attente avant de lire les compteurs d'appels de Microcks, en secondes.", "Wait before reading Microcks' call counters, in seconds."),
    "services.collector": ("Le Collector OpenTelemetry qui écrit les traces en fichiers OTLP JSON.", "The OpenTelemetry Collector that writes traces to OTLP JSON files."),
    "services.collector.mode": ("`auto` : un Collector propre au run ; `url` : un Collector existant ; `off` : pas de traces.", "`auto`: a run-scoped Collector; `url`: an existing Collector; `off`: no traces."),
    "services.collector.url": ("Point d'entrée OTLP du Collector existant (mode `url`).", "OTLP endpoint of the existing Collector (`url` mode)."),
    "services.collector.dir": ("Dossier où le Collector existant écrit ses fichiers OTLP JSON.", "Folder where the existing Collector writes its OTLP JSON files."),
    "services.ports": ("Ports fixes par service (nom → port) ; sinon des ports libres sont choisis.", "Fixed ports per service (name → port); otherwise free ports are chosen."),
    "services.offline": ("N'utilise que le cache et le bundle hors ligne : aucun téléchargement.", "Uses only the cache and the offline bundle: no download."),
    "services.stage_timeout_s": ("Délai maximal par étape, en secondes.", "Timeout per stage, in seconds."),
    "analysis": ("Réglages de l'analyse de parcours.", "Settings of the journey analysis."),
    "analysis.min_confidence": ("Confiance minimale d'un signal pour compter dans `forbid` d'un budget ; les autres sont listés à part.", "Minimum confidence for a signal to count in a budget's `forbid`; the others are listed separately."),
    "analysis.signals": ("Seuils par type de signal (type → seuils), par exemple `n_plus_one: {min_calls: 3}`.", "Thresholds per signal kind (kind → thresholds), for example `n_plus_one: {min_calls: 3}`."),
    "analysis.min_value_length": ("Longueur minimale d'une valeur pour relier une réponse à une requête suivante (lignage par empreintes).", "Minimum length of a value for linking a response to a later request (lineage through hashes)."),
    "analysis.min_link_confidence": ("Confiance minimale d'un lien inféré pour devenir une expression d'exécution du workflow généré.", "Minimum confidence of an inferred link to become a runtime expression of the generated workflow."),
    "analysis.disabled": ("Types de signaux désactivés.", "Disabled signal kinds."),
    "methodology": ("Coefficients d'énergie et de carbone ; chaque valeur porte `low`, `high`, `source` (et `year` pour le carbone).", "Energy and carbon coefficients; each value carries `low`, `high`, `source` (and `year` for carbon)."),
    "methodology.network_kwh_per_gb": ("Intensité réseau en kWh par GB décimal ; par défaut 0,059 (SWD v4), plage 0,059 à 0,81 (SWD v3).", "Network intensity in kWh per decimal GB; default 0.059 (SWD v4), range 0.059 to 0.81 (SWD v3)."),
    "methodology.server_power_w": ("Puissance d'un composant réel occupé, en W ; par défaut 25 (hypothèse saison 1), plage 12,5 à 37,5.", "Power of a busy real component, in W; default 25 (season-1 assumption), range 12.5 to 37.5."),
    "methodology.carbon_intensity_g_per_kwh": ("Intensité carbone en gCO2e par kWh, sans valeur par défaut : sans valeur citée, pas de chiffre carbone.", "Carbon intensity in gCO2e per kWh, with no default: without a cited value, no carbon figure."),
    "methodology.mock_wh_per_call": ("Énergie attribuée à chaque appel servi par un mock, en Wh.", "Energy attributed to each call served by a mock, in Wh."),
    "budgets": ("Budgets par parcours (id → règles) : `max_calls`, `max_wire_kb`, `max_latency_ms`, `max_carbon_g`, `forbid`, `regression` et `enforce_timing` (règles de temps bloquantes en profils `ci` et `lab`).", "Budgets per journey (id → rules): `max_calls`, `max_wire_kb`, `max_latency_ms`, `max_carbon_g`, `forbid`, `regression` and `enforce_timing` (timing rules that fail in the `ci` and `lab` profiles)."),
    "simulation": ("Réglages de la simulation sur mocks.", "Settings of the simulation on mocks."),
    "simulation.variant_version": ("Version Microcks du contrat amélioré ; `{version}` est la version du contrat d'origine.", "Microcks version of the improved contract; `{version}` is the original contract's version."),
    "simulation.apply": ("Transformations appliquées au plan : `batch`, `fields`, `dedupe`, `compression`, `conditional_get`, `events`.", "Transformations applied to the plan: `batch`, `fields`, `dedupe`, `compression`, `conditional_get`, `events`."),
    "report": ("Restitution : rapports, résumé et tableau de bord.", "Output: reports, summary and dashboard."),
    "report.dir": ("Dossier des runs (`runs/<id>`, `index.json`, `latest.json`).", "Folder of the runs (`runs/<id>`, `index.json`, `latest.json`)."),
    "report.lang": ("Langue du résumé et du tableau de bord.", "Language of the summary and the dashboard."),
    "report.open": ("Ouvre le tableau de bord à la fin du run.", "Opens the dashboard at the end of the run."),
    "report.keep_runs": ("Nombre de runs conservés ; les runs de secours ne sont jamais supprimés.", "Number of runs kept; fallback runs are never pruned."),
    "safety": ("Règles de sécurité appliquées à chaque appel et à chaque donnée.", "Safety rules applied to every call and every piece of data."),
    "safety.allow_hosts": ("Hôtes que greenapi peut appeler ou relayer (`*.exemple.org` accepté).", "Hosts greenapi may call or forward to (`*.example.org` accepted)."),
    "safety.allow_writes": ("Autorise POST, PUT, PATCH et DELETE hors du Microcks propre au run.", "Allows POST, PUT, PATCH and DELETE outside the run-scoped Microcks."),
    "safety.capture_bodies": ("Ajoute aux mocks des exemples enregistrés ; à réserver au trafic synthétique.", "Adds recorded examples to the mocks; for synthetic traffic only."),
    "safety.keep_recordings": ("Garde les enregistrements et traces bruts après un run réussi (sinon supprimés ; `greenapi clean` les efface).", "Keeps raw recordings and traces after a successful run (otherwise deleted; `greenapi clean` removes them)."),
    "safety.bind": ("Adresse d'écoute des services locaux ; autre chose que la boucle locale déclenche un avertissement.", "Bind address of the local services; anything but loopback triggers a warning."),
    "safety.secret_headers": ("En-têtes masqués en plus de `Authorization`, `Proxy-Authorization`, `Cookie` et `Set-Cookie`.", "Headers masked in addition to `Authorization`, `Proxy-Authorization`, `Cookie` and `Set-Cookie`."),
    "safety.secret_fields": ("Champs masqués sans empreinte : nom du champ ou pointeur JSON complet (`/client/iban`).", "Fields masked without a hash: field name or full JSON pointer (`/customer/iban`)."),
    "ci": ("Comportement en intégration continue.", "Behaviour in continuous integration."),
    "ci.strict": ("Une observation incomplète donne le code de sortie 4 au lieu d'un avertissement.", "An incomplete observation gives exit code 4 instead of a warning."),
    "ci.baseline": ("`journeys-report.json` de référence pour les règles `regression`.", "Reference `journeys-report.json` for the `regression` rules."),
    "ci.allow_no_baseline": ("En mode strict, accepte l'absence de référence : les règles `regression` passent avec un avis au lieu du code 4.", "In strict mode, accepts a missing baseline: the `regression` rules pass with a notice instead of exit 4."),
    "plugins": ("Modules Python chargés comme plugins (à relire comme du code).", "Python modules loaded as plugins (review them like code)."),
}

TEXT = {
    "fr": {
        "title": "Référence de configuration",
        "intro": [
            "Page générée par `python -m greenapi.docgen --write` à partir de `greenapi/resources/greenapi.schema.json` ; ne pas la modifier à la main.",
            "",
            "La configuration se lit dans cet ordre, la dernière source l'emportant : valeurs par défaut, profil, `greenapi.yaml`, "
            f"variables d'environnement `{ENV_PREFIX}A__B__C` (par exemple `{ENV_PREFIX}REPORT__LANG=en`), options `--set a.b=valeur`, puis les options de la commande.",
            "Une clé inconnue est refusée avec une suggestion. Les chemins relatifs se lisent depuis le dossier du fichier de configuration.",
            "`greenapi.yaml` lance des commandes et charge des plugins : relisez-le comme du code.",
        ],
        "columns": ("Clé", "Type", "Défaut", "Valeurs", "Description"),
        "profiles": "Profils",
        "profiles_intro": "Chaque profil remplace ces valeurs par défaut (voir aussi [la page des profils](profils.md)) :",
        "item": "chaque élément",
        "none": "aucune",
        "types": {"string": "texte", "integer": "entier", "number": "nombre", "boolean": "booléen", "object": "objet", "array": "liste", "null": "null", "map": "table"},
        "list_of": "liste de {}",
        "map_of": "table de {}",
        "min": "≥ {}",
    },
    "en": {
        "title": "Configuration reference",
        "intro": [
            "Generated by `python -m greenapi.docgen --write` from `greenapi/resources/greenapi.schema.json`; do not edit by hand.",
            "",
            "Configuration is read in this order, the last source winning: defaults, profile, `greenapi.yaml`, "
            f"environment variables `{ENV_PREFIX}A__B__C` (for example `{ENV_PREFIX}REPORT__LANG=en`), `--set a.b=value` options, then the command's options.",
            "An unknown key is refused with a suggestion. Relative paths are read from the configuration file's folder.",
            "`greenapi.yaml` runs commands and loads plugins: review it like code.",
        ],
        "columns": ("Key", "Type", "Default", "Values", "Description"),
        "profiles": "Profiles",
        "profiles_intro": "Each profile replaces these defaults (see also [the profiles page](profiles.md)):",
        "item": "each item",
        "none": "none",
        "types": {"string": "string", "integer": "integer", "number": "number", "boolean": "boolean", "object": "object", "array": "list", "null": "null", "map": "map"},
        "list_of": "list of {}",
        "map_of": "map of {}",
        "min": "≥ {}",
    },
}


def load_schema() -> dict[str, Any]:
    return json.loads(files("greenapi.resources").joinpath("greenapi.schema.json").read_text(encoding="utf-8"))


def schema_keys(node: dict[str, Any], prefix: str = "") -> Iterator[tuple[str, dict[str, Any]]]:
    """Every documented key, depth first, in the schema's order."""
    for name, child in (node.get("properties") or {}).items():
        key = f"{prefix}.{name}" if prefix else name
        yield key, child
        if child.get("properties"):
            yield from schema_keys(child, key)
        items = child.get("items")
        if isinstance(items, dict) and items.get("properties"):
            yield from schema_keys(items, f"{key}[]")


def _type(node: dict[str, Any], text: dict[str, Any]) -> str:
    names = text["types"]
    kinds = node.get("type")
    kinds = kinds if isinstance(kinds, list) else [kinds]
    rendered = []
    for kind in kinds:
        if kind == "array":
            item = (node.get("items") or {}).get("type", "object")
            rendered.append(text["list_of"].format(names.get(item, item)))
        elif kind == "object" and not node.get("properties") and node.get("additionalProperties") not in (False, None):
            extra = node["additionalProperties"]
            inner = extra.get("type") if isinstance(extra, dict) else None
            rendered.append(text["map_of"].format(names.get(inner, inner)) if inner else names["map"])
        else:
            rendered.append(names.get(kind, str(kind)))
    result = " \\| ".join(rendered)
    if "minimum" in node:
        result += " " + text["min"].format(node["minimum"])
    return result


def _default(key: str, node: dict[str, Any]) -> str:
    if "[]" in key or node.get("properties"):
        return "—"
    value: Any = DEFAULTS
    for part in key.split("."):
        if not isinstance(value, dict) or part not in value:
            return "—"
        value = value[part]
    return f"`{_inline(value)}`"


def _inline(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return "[" + ", ".join(_inline(item) for item in value) + "]"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{name}: {_inline(item)}" for name, item in value.items()) + "}"
    return str(value)


def _flatten(values: dict[str, Any], prefix: str = "") -> Iterator[tuple[str, Any]]:
    for name, value in values.items():
        key = f"{prefix}.{name}" if prefix else name
        if isinstance(value, dict) and value:
            yield from _flatten(value, key)
        else:
            yield key, value


def missing_descriptions(schema: dict[str, Any] | None = None) -> list[str]:
    schema = schema or load_schema()
    return [key for key, _ in schema_keys(schema) if key not in DESCRIPTIONS]


def render(lang: str, schema: dict[str, Any] | None = None) -> str:
    schema = schema or load_schema()
    text = TEXT[lang]
    index = 0 if lang == "fr" else 1
    lines = [f"# {text['title']}", "", *text["intro"], ""]
    sections: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for key, node in schema_keys(schema):
        sections.setdefault(key.split(".", 1)[0].split("[", 1)[0], []).append((key, node))
    for section, keys in sections.items():
        lines += [f"## `{section}`", "", "| " + " | ".join(text["columns"]) + " |", "|---|---|---|---|---|"]
        for key, node in keys:
            values = ", ".join(f"`{_inline(item)}`" for item in node.get("enum", [])) or ""
            description = DESCRIPTIONS.get(key, ("", ""))[index].replace("|", "\\|")
            lines.append(f"| `{key}` | {_type(node, text)} | {_default(key, node)} | {values} | {description} |")
        lines.append("")
    lines += [f"## {text['profiles']}", "", text["profiles_intro"], ""]
    for name, overrides in PROFILES.items():
        changes = ", ".join(f"`{key}: {_inline(value)}`" for key, value in _flatten(overrides)) or text["none"]
        lines.append(f"* `{name}` : {changes}" if lang == "fr" else f"* `{name}`: {changes}")
    return "\n".join(lines) + "\n"


def stale_pages(root: Path = ROOT) -> list[Path]:
    return [path for lang, path in PAGES.items() if not (root / path).is_file() or (root / path).read_text(encoding="utf-8") != render(lang)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m greenapi.docgen", description="Configuration reference pages from the JSON Schema.")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true", help="exit 1 when a page is stale or a key undocumented")
    action.add_argument("--write", action="store_true", help="rewrite the pages")
    parser.add_argument("--root", type=Path, default=ROOT, help="repository root")
    args = parser.parse_args(argv)
    missing = missing_descriptions()
    if missing:
        print("keys without a description: " + ", ".join(missing), file=sys.stderr)
        return 1
    if args.write:
        for lang, path in PAGES.items():
            target = args.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(render(lang), encoding="utf-8")
            print(f"wrote {path.as_posix()}")
        return 0
    stale = stale_pages(args.root)
    for path in stale:
        print(f"{path.as_posix()} is stale: run python -m greenapi.docgen --write", file=sys.stderr)
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
