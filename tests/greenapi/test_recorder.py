from __future__ import annotations

import gzip
import http.client
import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from greenapi.errors import EXIT_ENVIRONMENT, EnvironmentProblem
from greenapi.har import load_har
from greenapi.observers.recorder import RecordingProxy
from greenapi.ports import free_port
from greenapi.safety import KeyedHasher, SafetyError, SafetyPolicy, ValueDictionary

from tests.greenapi.fakes import FakeUpstream

QUOTE = json.dumps(
    {"id": "D-42", "customer": {"name": "Ana Example", "email": "ana@example.test"}, "lines": [{"sku": "P-001", "qty": 2}]}
).encode()


def request(url: str, method: str = "GET", path: str = "/", body: bytes | None = None, headers: dict | None = None):
    parts = urlsplit(url)
    connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=10)
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        connection.close()


def upstream_handler(method, path, headers, body):
    if path.startswith("/devis/") and method == "GET":
        return 200, {"Content-Type": "application/json", "ETag": '"v1"', "Cache-Control": "no-cache"}, QUOTE
    if path == "/gzip":
        return 200, {"Content-Type": "application/json", "Content-Encoding": "gzip"}, gzip.compress(QUOTE, mtime=0)
    if path == "/brotli":
        return 200, {"Content-Type": "application/json", "Content-Encoding": "br"}, b"\x8b\x00\x80opaque"
    if path == "/events":
        return 200, {"Content-Type": "text/event-stream"}, iter(
            [b'data: {"statut": "EN_COURS"}\n\n', b"__sleep__", b'data: {"statut": "PRET"}\n\n', b"data: done\n\n"]
        )
    if path == "/created":
        return 201, {"Location": "http://upstream.invalid/x", "Content-Type": "application/json"}, b"{}"
    if method == "POST":
        return 201, {"Content-Type": "application/json"}, json.dumps({"received": len(body)}).encode()
    return 404, {"Content-Type": "text/plain"}, b"missing"


class RecorderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.hasher = KeyedHasher(b"k" * 32)
        self.upstream = FakeUpstream(upstream_handler).__enter__()
        self.addCleanup(self.upstream.__exit__, None, None, None)

    def proxy(self, **policy: object) -> RecordingProxy:
        settings = {"allow_hosts": ("127.0.0.1", "localhost"), **policy}
        dictionary = ValueDictionary(self.hasher)
        dictionary.add("P-001", "contract:pricing#/example")
        proxy = RecordingProxy(policy=SafetyPolicy(**settings), hasher=self.hasher, dictionary=dictionary, log=lambda m: None)
        self.addCleanup(proxy.stop)
        return proxy

    def record(self, proxy: RecordingProxy, action) -> list[dict]:
        path = Path(self.temp.name) / "session.har"
        proxy.open_session("record", path=path, journey="getQuote")
        action()
        session = proxy.close_session()
        self.assertTrue(path.exists())
        self.assertEqual(load_har(path)["log"]["entries"], session.entries)
        return session.entries

    def test_forwards_identity_body_and_measures_sizes(self) -> None:
        proxy = self.proxy()
        route = proxy.add_route("ingress", self.upstream.base_url, direction="ingress", service="demo",
                                mode="target", templates=["/devis/{id}"], operations={("GET", "/devis/{id}"): "getQuote"})
        received = {}

        def action():
            received["reply"] = request(route.url, path="/devis/D-42?expand=lines")

        [entry] = self.record(proxy, action)
        status, headers, body = received["reply"]
        self.assertEqual((status, body), (200, QUOTE))
        meta = entry["_greenapi"]
        self.assertEqual(meta["path_template"], "/devis/{id}")
        self.assertEqual(meta["operation"], "getQuote")
        self.assertEqual(meta["journey"], "getQuote")
        self.assertEqual(meta["wire_bytes"], len(QUOTE))
        self.assertEqual(meta["decoded_bytes"], len(QUOTE))
        self.assertEqual(meta["gzip_estimate_bytes"], len(gzip.compress(QUOTE, compresslevel=6, mtime=0)))
        self.assertEqual(entry["response"]["bodySize"], len(QUOTE))
        self.assertEqual(meta["path_params"][0]["hash"], self.hasher.hash("D-42"))
        self.assertIn("/customer/email", {f["path"] for f in meta["response_fields"]})
        self.assertEqual(meta["etag"], self.hasher.hash('"v1"'))
        self.assertEqual(meta["cache_control"], "no-cache")
        synthetic = [f for f in meta["response_fields"] if f["path"] == "/lines/0/sku"][0]
        self.assertEqual(synthetic["synthetic"], "P-001")
        text = (Path(self.temp.name) / "session.har").read_text()
        for value in ("D-42", "Ana Example", "ana@example.test", '"v1"'):
            self.assertNotIn(value, text)
        self.assertEqual(entry["request"]["url"], self.upstream.base_url + "/devis/{id}")
        self.assertTrue(entry["request"]["queryString"][0]["value"].startswith("hmac:"))

    def test_gzip_is_relayed_unchanged_and_decoded_for_sizes(self) -> None:
        proxy = self.proxy()
        route = proxy.add_route("pricing", self.upstream.base_url, direction="egress", mode="real")
        compressed = gzip.compress(QUOTE, mtime=0)
        replies = []
        [entry] = self.record(proxy, lambda: replies.append(request(route.url, path="/gzip", headers={"Accept-Encoding": "gzip"})))
        self.assertEqual(replies[0][2], compressed)
        meta = entry["_greenapi"]
        self.assertEqual((meta["wire_bytes"], meta["decoded_bytes"]), (len(compressed), len(QUOTE)))
        self.assertIsNone(meta["gzip_estimate_bytes"])
        self.assertEqual(meta["content_encoding"], "gzip")
        self.assertEqual(meta["accept_encoding"], "gzip")
        self.assertEqual(entry["response"]["content"]["compression"], len(QUOTE) - len(compressed))

    def test_brotli_keeps_wire_bytes_and_unknown_decoded_size(self) -> None:
        proxy = self.proxy()
        route = proxy.add_route("pricing", self.upstream.base_url, direction="egress", mode="real")
        [entry] = self.record(proxy, lambda: request(route.url, path="/brotli"))
        meta = entry["_greenapi"]
        self.assertEqual(meta["wire_bytes"], len(b"\x8b\x00\x80opaque"))
        self.assertIsNone(meta["decoded_bytes"])
        self.assertIn("br", meta["decode_problem"])
        self.assertEqual(entry["response"]["content"]["size"], -1)

    def test_masks_secrets_and_hashes_other_values(self) -> None:
        proxy = self.proxy(allow_writes=True, secret_headers=frozenset({"x-api-key"}), secret_fields=frozenset({"password"}))
        route = proxy.add_route("pricing", self.upstream.base_url, direction="egress", mode="real")
        body = json.dumps({"login": "ana", "password": "s3cret"}).encode()
        headers = {"Authorization": "Bearer tok-123", "Cookie": "sid=abc", "X-Api-Key": "key-9",
                   "X-Custom": "visible?", "Content-Type": "application/json", "Accept-Encoding": "gzip"}
        [entry] = self.record(proxy, lambda: request(route.url, "POST", "/login?user=ana", body, headers))
        shown = {h["name"].lower(): h["value"] for h in entry["request"]["headers"]}
        self.assertEqual(shown["authorization"], "[MASKED]")
        self.assertEqual(shown["cookie"], "[MASKED]")
        self.assertEqual(shown["x-api-key"], "[MASKED]")
        self.assertTrue(shown["x-custom"].startswith("hmac:"))
        self.assertEqual(shown["content-type"], "application/json")
        self.assertEqual(shown["accept-encoding"], "gzip")
        fields = {f["path"]: f for f in entry["_greenapi"]["request_fields"]}
        self.assertEqual(fields["/password"], {"path": "/password", "type": "string", "masked": True})
        self.assertEqual(fields["/login"]["hash"], self.hasher.hash("ana"))
        self.assertEqual(entry["request"]["postData"], {"mimeType": "application/json", "text": "", "_omitted": True})
        dumped = json.dumps(entry)
        for value in ("tok-123", "sid=abc", "key-9", "visible?", "s3cret", '"ana"'):
            self.assertNotIn(value, dumped)
        self.assertEqual(self.upstream.requests[-1]["body"], body)

    def test_captures_bodies_only_when_enabled_and_still_masks(self) -> None:
        proxy = self.proxy(allow_writes=True, capture_bodies=True, secret_fields=frozenset({"password"}))
        route = proxy.add_route("pricing", self.upstream.base_url, direction="egress", mode="real")
        body = json.dumps({"login": "ana", "password": "s3cret"}).encode()
        [entry] = self.record(proxy, lambda: request(route.url, "POST", "/login", body, {"Content-Type": "application/json"}))
        self.assertEqual(json.loads(entry["request"]["postData"]["text"]), {"login": "ana", "password": "[MASKED]"})
        self.assertEqual(json.loads(entry["response"]["content"]["text"]), {"received": len(body)})
        self.assertTrue(entry["_greenapi"]["body_captured"])

    def test_correlation_headers_and_baggage(self) -> None:
        proxy = self.proxy()
        ingress = proxy.add_route("ingress", self.upstream.base_url, direction="ingress", mode="target")
        egress = proxy.add_route("pricing", self.upstream.base_url, direction="egress", mode="real")
        trace = "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01"

        def action():
            request(ingress.url, path="/devis/D-1", headers={
                "traceparent": trace, "x-greenapi-journey": "getQuote", "x-greenapi-step": "getQuote", "x-greenapi-run": "2"})
            request(egress.url, path="/devis/D-1", headers={
                "traceparent": "00-0af7651916cd43dd8448eb211c80319c-00f067aa0ba902b7-01",
                "baggage": "greenapi.journey=getQuote,greenapi.step=getQuote,greenapi.run=2"})

        first, second = self.record(proxy, action)
        self.assertEqual(first["_greenapi"]["trace_id"], "0af7651916cd43dd8448eb211c80319c")
        self.assertEqual(first["_greenapi"]["parent_span_id"], "b7ad6b7169203331")
        self.assertEqual((first["_greenapi"]["step"], first["_greenapi"]["run"]), ("getQuote", "2"))
        self.assertEqual(second["_greenapi"]["direction"], "egress")
        self.assertEqual((second["_greenapi"]["journey"], second["_greenapi"]["step"]), ("getQuote", "getQuote"))
        traceparent = [h for h in first["request"]["headers"] if h["name"].lower() == "traceparent"]
        self.assertEqual(traceparent[0]["value"], trace)

    def test_unreachable_upstream_gets_502_and_is_recorded(self) -> None:
        proxy = self.proxy()
        dead = f"http://127.0.0.1:{free_port()}"
        route = proxy.add_route("pricing", dead, direction="egress", mode="real")
        replies = []
        [entry] = self.record(proxy, lambda: replies.append(request(route.url, path="/tarifs/P-001")))
        status, _, body = replies[0]
        self.assertEqual(status, 502)
        self.assertIn("unreachable", json.loads(body)["error"])
        self.assertEqual(entry["response"]["status"], 502)
        self.assertIn("unreachable", entry["_greenapi"]["error"])
        self.assertEqual(len(proxy.failures), 1)

    def test_refuses_writes_to_real_dependency_without_allow_writes(self) -> None:
        proxy = self.proxy(allow_writes=False)
        route = proxy.add_route("pricing", self.upstream.base_url, direction="egress", mode="real")
        replies = []
        [entry] = self.record(proxy, lambda: replies.append(request(route.url, "POST", "/devis", b"{}", {"Content-Type": "application/json"})))
        self.assertEqual(replies[0][0], 403)
        self.assertEqual(self.upstream.requests, [])
        self.assertTrue(entry["_greenapi"]["refused"])
        self.assertEqual(len(proxy.refusals), 1)

    def test_refuses_routes_to_hosts_outside_the_allow_list(self) -> None:
        proxy = self.proxy()
        with self.assertRaises(SafetyError) as refused:
            proxy.add_route("pricing", "https://pricing.example.org", direction="egress", mode="real")
        self.assertIn("pricing.example.org", str(refused.exception))
        trusted = RecordingProxy(policy=SafetyPolicy(allow_hosts=()).with_trusted("http://127.0.0.1:1"), log=lambda m: None)
        self.addCleanup(trusted.stop)
        trusted.add_route("pricing", "http://127.0.0.1:1/rest/Pricing/1.0", direction="egress", mode="mock")

    def test_only_records_inside_sessions_and_waits_for_in_flight_calls(self) -> None:
        proxy = self.proxy()
        route = proxy.add_route("ingress", self.upstream.base_url, direction="ingress", mode="target")
        request(route.url, path="/devis/outside")
        proxy.open_session("replay", journey="getQuote")
        worker = threading.Thread(target=lambda: request(route.url, path="/events"))
        worker.start()
        worker.join()
        session = proxy.close_session()
        self.assertEqual(len(session.entries), 1)
        self.assertEqual(session.entries[0]["_greenapi"]["path_template"], "/events")
        request(route.url, path="/devis/after")
        self.assertIsNone(proxy.session)

    def test_relays_event_streams_and_counts_events(self) -> None:
        proxy = self.proxy()
        route = proxy.add_route("ingress", self.upstream.base_url, direction="ingress", mode="target")
        replies = []
        [entry] = self.record(proxy, lambda: replies.append(request(route.url, path="/events")))
        self.assertIn(b'"PRET"', replies[0][2])
        self.assertEqual(replies[0][1].get("Transfer-Encoding"), "chunked")
        meta = entry["_greenapi"]
        self.assertTrue(meta["streamed"])
        self.assertEqual(meta["stream_events"], 3)
        self.assertEqual([f["path"] for f in meta["response_fields"]], ["/statut"])

    def test_chunked_request_body_and_location_rewrite(self) -> None:
        proxy = self.proxy(allow_writes=True)
        route = proxy.add_route("ingress", self.upstream.base_url, direction="ingress", mode="target")
        parts = urlsplit(route.url)
        connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=10)
        connection.request("POST", "/devis", body=iter([b'{"a":', b"1}"]), headers={"Content-Type": "application/json"},
                           encode_chunked=True)
        response = connection.getresponse()
        self.assertEqual(json.loads(response.read()), {"received": 7})
        connection.close()
        self.assertEqual(self.upstream.requests[-1]["body"], b'{"a":1}')
        route2 = proxy.add_route("loc", "http://127.0.0.1:%d" % urlsplit(self.upstream.base_url).port,
                                 direction="ingress", mode="target")
        status, headers, _ = request(route2.url, path="/created")
        self.assertEqual(status, 201)
        self.assertEqual(headers["Location"], "http://upstream.invalid/x")

    def test_port_in_use_is_an_environment_problem(self) -> None:
        holder = socket.socket()
        holder.bind(("127.0.0.1", 0))
        holder.listen(1)
        self.addCleanup(holder.close)
        proxy = self.proxy()
        with self.assertRaises(EnvironmentProblem) as problem:
            proxy.add_route("ingress", self.upstream.base_url, direction="ingress", mode="target",
                            port=holder.getsockname()[1], port_key="ingress")
        self.assertEqual(problem.exception.exit_code, EXIT_ENVIRONMENT)
        self.assertIn("services.ports.ingress", problem.exception.describe())


if __name__ == "__main__":
    unittest.main()
