"""Python twin of the demo quote orchestrator (standard library only).

Same API, same journey and same anti-patterns as the Spring Boot orchestrator
in ``../orchestrator``; it lets the tests, CI and machines without a JDK run
the full pipeline. Synthetic data only.

    CLIENTS_API_URL=... TARIFICATION_API_URL=... DOCUMENTS_API_URL=... \\
        python quote_twin.py --port 8095

``QUOTE_VARIANT`` selects the fixed variants (P11-T02): ``baseline`` (default),
``optimise`` (every remedy) or a comma list of ``dedupe``, ``batch``,
``fields``, ``cache``, ``compression`` and ``parallel``. The event stream
``/devis/{id}/evenements`` always exists; the optimised client uses it
instead of polling.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import secrets
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

REMEDIES = ("dedupe", "batch", "fields", "cache", "compression", "parallel")
READY_AFTER_READS = 3
DOCUMENT_FIELDS = ("statut", "niveauRisque", "bonusMalus")


def variant_from_env(value: str | None) -> set[str]:
    text = (value or "baseline").strip().lower()
    if text in ("", "baseline", "base"):
        return set()
    if text in ("optimise", "optimised", "optimized", "all"):
        return set(REMEDIES)
    chosen = {item.strip() for item in text.split(",") if item.strip()}
    unknown = chosen - set(REMEDIES)
    if unknown:
        raise SystemExit(f"Unknown QUOTE_VARIANT remedies: {', '.join(sorted(unknown))}")
    return chosen


class Dependencies:
    """Outgoing calls: plain HTTP, W3C trace context and baggage propagated like the Java agent does."""

    def __init__(self, remedies: set[str]) -> None:
        self.remedies = remedies
        self.urls = {
            "clients": os.environ["CLIENTS_API_URL"].rstrip("/"),
            "tarification": os.environ["TARIFICATION_API_URL"].rstrip("/"),
            "documents": os.environ["DOCUMENTS_API_URL"].rstrip("/"),
        }
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.cache: dict[str, tuple[str, Any]] = {}
        self.lock = threading.Lock()

    def call(self, service: str, method: str, path: str, incoming: dict[str, str], body: Any = None) -> Any:
        url = self.urls[service] + path
        headers = {"Accept": "application/json"}
        trace = incoming.get("traceparent")
        if trace and len(trace.split("-")) == 4:
            version, trace_id, _parent, flags = trace.split("-")
            headers["traceparent"] = f"{version}-{trace_id}-{secrets.token_hex(8)}-{flags}"
        if incoming.get("baggage"):
            headers["baggage"] = incoming["baggage"]
        if "compression" in self.remedies:
            headers["Accept-Encoding"] = "gzip"
        cached = None
        if "cache" in self.remedies and method == "GET":
            with self.lock:
                cached = self.cache.get(url)
            if cached:
                headers["If-None-Match"] = cached[0]
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with self.opener.open(request, timeout=30) as response:
                payload = response.read()
                if (response.headers.get("Content-Encoding") or "").lower() == "gzip":
                    payload = gzip.decompress(payload)
                value = json.loads(payload.decode("utf-8")) if payload else None
                etag = response.headers.get("ETag")
                if "cache" in self.remedies and method == "GET" and etag:
                    with self.lock:
                        self.cache[url] = (etag, value)
                return value
        except urllib.error.HTTPError as error:
            if error.code == 304 and cached is not None:
                return cached[1]
            raise


class Store:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.counter = 0
        self.quotes: dict[str, dict[str, Any]] = {
            "D-DEMO": {
                "id": "D-DEMO",
                "clientId": "C-1001",
                "statut": "PRET",
                "lignes": [{"produitId": "P-AUTO", "libelle": "Assurance automobile tous risques", "primeAnnuelle": 612.4}],
                "primeTotale": 612.4,
                "devise": "EUR",
                "_reads": READY_AFTER_READS,
                "_dossierId": "DOS-4242",
                "_client": {"nom": "Martin", "prenom": "Camille"},
            }
        }

    def create(self, quote: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self.counter += 1
            quote["id"] = f"D-{self.counter:04d}"
            quote["_reads"] = 0
            self.quotes[quote["id"]] = quote
            return quote

    def read_status(self, quote_id: str) -> dict[str, Any] | None:
        with self.lock:
            quote = self.quotes.get(quote_id)
            if quote is None:
                return None
            quote["_reads"] += 1
            if quote["_reads"] >= READY_AFTER_READS:
                quote["statut"] = "PRET"
            return {"id": quote["id"], "statut": quote["statut"]}


def public(quote: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in quote.items() if not key.startswith("_")}


def only_fields(value: dict[str, Any], fields: str | None) -> dict[str, Any]:
    if not fields:
        return value
    wanted = [name.strip() for name in fields.split(",") if name.strip()]
    return {name: value[name] for name in wanted if name in value}


def make_handler(store: Store, dependencies: Dependencies) -> type[BaseHTTPRequestHandler]:
    remedies = dependencies.remedies

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "quote-twin/1.0"
        sys_version = ""

        def log_message(self, format: str, *args: Any) -> None:
            if os.environ.get("QUOTE_TWIN_LOG"):
                sys.stderr.write("%s - %s\n" % (self.address_string(), format % args))

        def incoming(self) -> dict[str, str]:
            return {name.lower(): value for name, value in self.headers.items()}

        def reply(self, status: int, value: Any, *, etag: bool = False, cache: str | None = None) -> None:
            body = json.dumps(value, ensure_ascii=False).encode("utf-8")
            headers = {"Content-Type": "application/json"}
            if etag:
                tag = '"' + hashlib.sha256(body).hexdigest()[:16] + '"'
                headers["ETag"] = tag
                if self.headers.get("If-None-Match") == tag:
                    self.send_response(304)
                    self.send_header("ETag", tag)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
            if cache:
                headers["Cache-Control"] = cache
            if "gzip" in (self.headers.get("Accept-Encoding") or "").lower() and len(body) > 256:
                body = gzip.compress(body, 6)
                headers["Content-Encoding"] = "gzip"
                headers["Vary"] = "Accept-Encoding"
            self.send_response(status)
            for name, header in headers.items():
                self.send_header(name, header)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def problem(self, status: int, message: str) -> None:
            self.reply(status, {"status": status, "message": message})

        # -- routes -------------------------------------------------------------
        def do_GET(self) -> None:  # noqa: N802
            parts = urlsplit(self.path)
            query = {key: values[-1] for key, values in parse_qs(parts.query).items()}
            segments = [segment for segment in parts.path.split("/") if segment]
            try:
                if parts.path in ("/actuator/health", "/health"):
                    return self.reply(200, {"status": "UP"})
                if segments == ["devis"]:
                    return self.list_quotes(query)
                if len(segments) == 2 and segments[0] == "devis":
                    quote = store.quotes.get(segments[1])
                    if quote is None:
                        return self.problem(404, "devis inconnu")
                    return self.reply(200, only_fields(public(quote), query.get("fields")), etag=True, cache="private, max-age=30")
                if len(segments) == 3 and segments[0] == "devis" and segments[2] == "statut":
                    status = store.read_status(segments[1])
                    if status is None:
                        return self.problem(404, "devis inconnu")
                    return self.reply(200, only_fields(status, query.get("fields")), cache="no-store")
                if len(segments) == 3 and segments[0] == "devis" and segments[2] == "synthese":
                    return self.summary(segments[1], query)
                if len(segments) == 3 and segments[0] == "devis" and segments[2] == "evenements":
                    return self.events(segments[1], query.get("fields"))
                return self.problem(404, "ressource inconnue")
            except (urllib.error.URLError, OSError, ValueError) as error:
                return self.problem(502, f"dépendance en échec : {error}")

        def do_POST(self) -> None:  # noqa: N802
            if urlsplit(self.path).path != "/devis":
                return self.problem(404, "ressource inconnue")
            length = int(self.headers.get("Content-Length") or 0)
            try:
                request = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                return self.problem(400, "JSON invalide")
            client_id = request.get("clientId")
            products = request.get("produits") or []
            if not client_id or not products:
                return self.problem(400, "clientId et produits sont obligatoires")
            try:
                quote = self.create_quote(str(client_id), [str(p) for p in products])
            except (urllib.error.URLError, OSError, ValueError) as error:
                return self.problem(502, f"dépendance en échec : {error}")
            return self.reply(201, public(quote))

        # -- journey -------------------------------------------------------------
        def create_quote(self, client_id: str, products: list[str]) -> dict[str, Any]:
            incoming = self.incoming()
            client = dependencies.call("clients", "GET", f"/clients/{client_id}", incoming)
            if "dedupe" not in remedies:
                # Anti-pattern (duplicate call): the billing address is read again with the same request.
                client = dependencies.call("clients", "GET", f"/clients/{client_id}", incoming)
            if "batch" in remedies:
                tariffs = dependencies.call("tarification", "POST", "/tarifs/batch", incoming, {"produitIds": products})["tarifs"]
            else:
                # Anti-pattern (N+1): one pricing call per quote line.
                tariffs = [dependencies.call("tarification", "GET", f"/tarifs/{product}", incoming) for product in products]
            lines = [
                {"produitId": tariff["produitId"], "libelle": tariff.get("libelle"), "primeAnnuelle": tariff["primeAnnuelle"]}
                for tariff in tariffs
            ]
            return store.create(
                {
                    "clientId": client_id,
                    "statut": "EN_COURS",
                    "lignes": lines,
                    "primeTotale": round(sum(line["primeAnnuelle"] for line in lines), 2),
                    "devise": "EUR",
                    "_dossierId": client["dossierId"],
                    "_client": {"nom": client["nom"], "prenom": client["prenom"]},
                }
            )

        def summary(self, quote_id: str, query: dict[str, str]) -> None:
            quote = store.quotes.get(quote_id)
            if quote is None:
                return self.problem(404, "devis inconnu")
            incoming = self.incoming()
            documents_path = f"/documents/{quote['_dossierId']}"
            if "fields" in remedies:
                documents_path += "?fields=" + ",".join(DOCUMENT_FIELDS)
            preferences_path = f"/clients/{quote['clientId']}/preferences"
            if "parallel" in remedies:
                results: dict[str, Any] = {}

                def fetch(key: str, service: str, path: str) -> None:
                    results[key] = dependencies.call(service, "GET", path, incoming)

                threads = [
                    threading.Thread(target=fetch, args=("documents", "documents", documents_path)),
                    threading.Thread(target=fetch, args=("preferences", "clients", preferences_path)),
                ]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join()
                documents, preferences = results["documents"], results["preferences"]
            else:
                # Anti-pattern (sequential): two independent calls one after the other.
                documents = dependencies.call("documents", "GET", documents_path, incoming)
                preferences = dependencies.call("clients", "GET", preferences_path, incoming)
            value = {
                "id": quote["id"],
                "client": quote["_client"],
                # Over-fetching: three fields used out of a ~200 KB document.
                "dossier": {name: documents.get(name) for name in DOCUMENT_FIELDS},
                "preferences": {"canal": preferences.get("canal"), "langue": preferences.get("langue")},
                "primeTotale": quote["primeTotale"],
            }
            return self.reply(200, only_fields(value, query.get("fields")), etag=True)

        def events(self, quote_id: str, fields: str | None = None) -> None:
            if quote_id not in store.quotes:
                return self.problem(404, "devis inconnu")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            while True:
                status = store.read_status(quote_id)
                event = f"event: statut\ndata: {json.dumps(only_fields(status, fields))}\n\n".encode("utf-8")
                self.wfile.write(event)
                self.wfile.flush()
                if status["statut"] == "PRET":
                    break

        def list_quotes(self, query: dict[str, str]) -> None:
            try:
                page = max(int(query.get("page", 0)), 0)
                size = min(max(int(query.get("size", 20)), 1), 100)
            except ValueError:
                return self.problem(400, "page et size doivent être des entiers")
            quotes = [public(quote) for quote in sorted(store.quotes.values(), key=lambda q: q["id"])]
            items = [only_fields(quote, query.get("fields")) for quote in quotes[page * size:(page + 1) * size]]
            following = f"/devis?page={page + 1}&size={size}" if (page + 1) * size < len(quotes) else None
            return self.reply(
                200, {"page": page, "size": size, "total": len(quotes), "items": items, "next": following},
                etag=True, cache="private, max-age=30",
            )

    return Handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=int(os.environ.get("QUOTE_PORT", "8095")))
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args(argv)
    remedies = variant_from_env(os.environ.get("QUOTE_VARIANT"))
    server = ThreadingHTTPServer((args.host, args.port), make_handler(Store(), Dependencies(remedies)))
    server.daemon_threads = True
    label = ", ".join(sorted(remedies)) or "baseline"
    print(f"quote twin listening on http://{args.host}:{args.port} (variant: {label})", flush=True)
    try:
        server.serve_forever(poll_interval=0.1)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
