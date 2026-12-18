"""Plays the quote journey ("parcours devis") once, through GREENAPI_BASE_URL.

Used by the ``command`` traffic source of the record stage (P11-T02):

    record:
      source: command
      command: python play_journey.py

Steps: create a quote, wait until it is ready, read its summary. The baseline
client polls ``/devis/{id}/statut``; with ``--events`` (or
``QUOTE_CLIENT=events``) it reads the event stream instead (AR01).
Inputs come from GREENAPI_INPUTS (the journey inputs file) or the defaults
below; all values are synthetic.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_INPUTS = {"clientId": "C-1001", "produits": ["P-AUTO", "P-HABITATION", "P-SANTE"]}
POLL_INTERVAL_S = 0.2
MAX_POLLS = 15


def load_inputs() -> dict[str, Any]:
    path = os.environ.get("GREENAPI_INPUTS")
    if not path or not Path(path).is_file():
        return dict(DEFAULT_INPUTS)
    import yaml

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    inputs = data.get("inputs", data)
    return {"clientId": inputs["clientId"], "produits": list(inputs["produits"])}


def request(opener: urllib.request.OpenerDirector, method: str, url: str, body: Any = None) -> Any:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    with opener.open(urllib.request.Request(url, data=data, method=method, headers=headers), timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def wait_with_events(opener: urllib.request.OpenerDirector, url: str) -> str:
    with opener.open(urllib.request.Request(url, headers={"Accept": "text/event-stream"}), timeout=30) as response:
        status = "EN_COURS"
        for raw in response:
            line = raw.decode("utf-8").strip()
            if line.startswith("data:"):
                status = json.loads(line[5:].strip()).get("statut", status)
                if status == "PRET":
                    break
        return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Play the quote journey once.")
    parser.add_argument("--base-url", default=os.environ.get("GREENAPI_BASE_URL", "http://127.0.0.1:8095"))
    parser.add_argument("--events", action="store_true", default=os.environ.get("QUOTE_CLIENT") == "events")
    args = parser.parse_args(argv)
    base = args.base_url.rstrip("/")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    inputs = load_inputs()

    quote = request(opener, "POST", f"{base}/devis", {"clientId": inputs["clientId"], "produits": inputs["produits"]})
    quote_id = quote["id"]
    print(f"devis {quote_id} créé ({len(quote.get('lignes') or [])} lignes)")
    if args.events:
        status = wait_with_events(opener, f"{base}/devis/{quote_id}/evenements")
    else:
        status = "EN_COURS"
        for _ in range(MAX_POLLS):
            status = request(opener, "GET", f"{base}/devis/{quote_id}/statut")["statut"]
            if status == "PRET":
                break
            time.sleep(POLL_INTERVAL_S)
    if status != "PRET":
        print(f"devis {quote_id} jamais prêt", file=sys.stderr)
        return 1
    summary = request(opener, "GET", f"{base}/devis/{quote_id}/synthese")
    print(f"synthèse : prime totale {summary.get('primeTotale')} EUR")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
