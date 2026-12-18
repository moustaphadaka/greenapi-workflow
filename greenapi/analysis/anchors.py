"""Official anchors of the flow signals and their ADR templates (P06-T02, P07-T01).

Rule titles are quoted verbatim, character for character, from the README of
API-Green-Score/APIGreenScore (main branch, read on 2026-12-18). Its LICENCE.md
publishes the titles under Creative Commons BY-NC-ND 4.0 and asks that they are
transmitted as is, with this credit: "The "API Green Score Repository (AGSR)" is
published by the API Thinking Collective". Do not edit a title here without
copying it again from the README.

Signals without an official rule are labelled analyzer extensions. The README
lists the compression rule as "USXX : Compressed Payload": a placeholder ID and
no score, hence the ``listed`` relation. The Creedengo title comes from
green-code-initiative/creedengo-rules-specifications (GCI72.json, read on
2026-12-18).
"""

from __future__ import annotations

import copy
from typing import Any

APIGREENSCORE_URL = "https://github.com/API-Green-Score/APIGreenScore"
APIGREENSCORE_SOURCE = "API-Green-Score/APIGreenScore (CC BY-NC-ND 4.0)"
APIGREENSCORE_CREDIT = (
    'The "API Green Score Repository (AGSR)" is published by the API Thinking Collective'
)
CREEDENGO_SOURCE = "green-code-initiative/creedengo-rules-specifications (GPL-3.0)"
TITLES_READ_ON = "2026-12-18"

SIGNAL_KINDS = (
    "n_plus_one",
    "sql_n_plus_one",
    "duplicate_call",
    "over_fetching",
    "uncached_exchange",
    "polling",
    "parallelisable_sequential",
    "uncompressed_exchange",
)


def _official(rule: str, title: str, relation: str) -> dict[str, str]:
    return {"rule": rule, "title": title, "relation": relation, "source": APIGREENSCORE_SOURCE}


# kind -> (anchors, extension)
_ANCHORS: dict[str, tuple[list[dict[str, str]], bool]] = {
    "n_plus_one": (
        [_official("US05", "Choose the correct API based on use case", "related")],
        True,
    ),
    "sql_n_plus_one": (
        [{"rule": "GCI72", "title": "Avoid SQL request in loop", "relation": "related", "source": CREEDENGO_SOURCE}],
        True,
    ),
    "duplicate_call": ([_official("DE02", "Use Cache", "covered")], False),
    "over_fetching": (
        [
            _official(
                "US04",
                "Optimize queries to limit the information returned to - what is strictly necessary",
                "covered",
            ),
            _official("DE08", "Implemented filtering mechanism to limit payload size", "covered"),
        ],
        False,
    ),
    "uncached_exchange": (
        [_official("DE03", "Use the cache efficiently to avoid useless resources consumption", "covered")],
        False,
    ),
    "polling": ([_official("AR01", "Use Event Driven Architecture", "covered")], False),
    "parallelisable_sequential": ([], True),
    "uncompressed_exchange": ([_official("USXX", "Compressed Payload", "listed")], False),
}

ADR_TEMPLATES: dict[str, str | None] = {
    "n_plus_one": "templates/adr/0012-batch-calls-us05.md",
    "duplicate_call": "templates/adr/0003-etag-caching-strategy.md",
    "uncached_exchange": "templates/adr/0003-etag-caching-strategy.md",
    "over_fetching": "templates/adr/0005-fields-filtering-de08.md",
    "polling": "templates/adr/0007-events-over-polling-ar01.md",
    "uncompressed_exchange": "templates/adr/0004-gzip-compression-middleware.md",
    "sql_n_plus_one": None,
    "parallelisable_sequential": None,
}

NO_TEMPLATE_REASONS: dict[str, str] = {
    "sql_n_plus_one": "No ADR template applies: fix the query loop in code (Creedengo GCI72).",
    "parallelisable_sequential": "No ADR template applies: the gain is latency only and no APIGreenScore rule covers it.",
}

FIELDS_USED_DEFINITION = (
    "A field is used when its value reaches a later request or the journey's response "
    "(lineage through keyed hashes). A field used only inside the orchestrator looks "
    "unused: over-fetching on such a field is a known false positive, reported with "
    "medium confidence."
)


def anchors_for(kind: str) -> tuple[list[dict[str, str]], bool]:
    """Anchors and extension flag of a signal kind; unknown kinds are extensions."""

    anchors, extension = _ANCHORS.get(kind, ([], True))
    return copy.deepcopy(anchors), extension


def adr_template_for(kind: str) -> str | None:
    return ADR_TEMPLATES.get(kind)


def attribution() -> dict[str, Any]:
    return {
        "apigreenscore": {
            "url": APIGREENSCORE_URL,
            "licence": "CC BY-NC-ND 4.0",
            "credit": APIGREENSCORE_CREDIT,
            "titles_read_on": TITLES_READ_ON,
        },
        "creedengo": {
            "url": "https://github.com/green-code-initiative/creedengo-rules-specifications",
            "licence": "GPL-3.0",
        },
    }
