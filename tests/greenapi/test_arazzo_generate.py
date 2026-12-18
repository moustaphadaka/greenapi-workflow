from __future__ import annotations

import http.client
import itertools
import json
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from greenapi.arazzo.generate import generate_workflow
from greenapi.arazzo.model import build_document
from greenapi.arazzo.runner import ArazzoRunner
from greenapi.har import load_har
from greenapi.observers.recorder import RecordingProxy
from greenapi.safety import KeyedHasher, SafetyPolicy, ValueDictionary

from tests.greenapi.fakes import FakeUpstream
from tests.greenapi.goldens import check_text

INPUTS = {"customerId": "C-0001", "lines": [{"sku": "P-001", "qty": 2}]}
STATUSES = ["EN_COURS", "PRET", "ARCHIVE"]


class QuoteJourneyService:
    def __init__(self) -> None:
        self.polls = 0

    def __call__(self, method, path, headers, body):
        reply = None
        if method == "POST" and path == "/devis":
            sent = json.loads(body)
            reply = {"id": "D-000042", "statut": "EN_COURS", "customerId": sent["customerId"], "code": "AB12"}
            return 201, {"Content-Type": "application/json"}, json.dumps(reply).encode()
        if path == "/devis/D-000042/statut":
            self.polls += 1
            reply = {"statut": "PRET" if self.polls >= 3 else "EN_COURS", "polls": self.polls}
        elif path == "/devis/D-000042":
            reply = {"id": "D-000042", "total": 241.5}
        elif path.startswith("/clients/C-0001"):
            reply = {"name": "Ana Example"}
        if reply is None:
            return 404, {"Content-Type": "application/json"}, b"{}"
        return 200, {"Content-Type": "application/json"}, json.dumps(reply).encode()


def call(base: str, method: str, path: str, body: dict | None = None) -> None:
    parts = urlsplit(base)
    connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=10)
    try:
        payload = json.dumps(body).encode() if body is not None else None
        connection.request(method, path, body=payload, headers={"Content-Type": "application/json"} if payload else {})
        connection.getresponse().read()
    finally:
        connection.close()


def record_journey(folder: Path, key: bytes) -> list[dict]:
    hasher = KeyedHasher(key)
    dictionary = ValueDictionary(hasher)
    dictionary.add(INPUTS, "inputs:getQuote")
    for index, statut in enumerate(STATUSES):
        dictionary.add(statut, f"contract:quotes#/components/schemas/Statut/enum/{index}")
    ticks = itertools.count()
    clock = lambda: 1_800_000_000 + next(ticks) * 0.005  # noqa: E731 - deterministic fake clock
    with FakeUpstream(QuoteJourneyService()) as upstream:
        proxy = RecordingProxy(policy=SafetyPolicy(allow_writes=True), hasher=hasher, dictionary=dictionary,
                               clock=clock, log=lambda m: None)
        try:
            route = proxy.add_route(
                "ingress", upstream.base_url, direction="ingress", mode="target",
                templates=["/devis", "/devis/{id}", "/devis/{id}/statut", "/clients/{id}"],
                operations={("POST", "/devis"): "createQuote", ("GET", "/devis/{id}"): "getQuote",
                            ("GET", "/devis/{id}/statut"): "getQuoteStatus", ("GET", "/clients/{id}"): "getCustomer"},
            )
            proxy.open_session("record", path=folder / "record.har", journey="getQuote")
            call(route.url, "POST", "/devis", INPUTS)
            for _ in range(3):
                call(route.url, "GET", "/devis/D-000042/statut")
            call(route.url, "GET", "/devis/D-000042")
            call(route.url, "GET", "/clients/C-0001?ref=AB12")
            proxy.close_session()
        finally:
            proxy.stop()
    return load_har(folder / "record.har")["log"]["entries"]


class GenerationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.entries = record_journey(Path(self.temp.name), b"a" * 32)

    def generate(self, entries=None):
        return generate_workflow(entries or self.entries, journey="getQuote", source_name="quotes")

    def test_infers_links_inputs_and_repetitions(self) -> None:
        generated = self.generate()
        steps = {step["stepId"]: step for step in generated.document["workflows"][0]["steps"]}
        self.assertEqual(list(steps), ["createQuote", "getQuoteStatus", "getQuote", "getCustomer"])
        status_step = steps["getQuoteStatus"]
        self.assertEqual(status_step["parameters"][0]["value"], "$steps.createQuote.outputs.id")
        self.assertEqual(status_step["parameters"][0]["x-greenapi-confidence"], "high")
        self.assertEqual(status_step["x-greenapi-repeat"]["count"], 3)
        self.assertEqual(status_step["x-greenapi-repeat"]["varying"], ["/polls", "/statut"])
        self.assertIn({"condition": "$response.body#/statut == 'PRET'"}, status_step["successCriteria"])
        self.assertEqual(status_step["onFailure"][0]["type"], "retry")
        self.assertEqual(steps["createQuote"]["outputs"], {"id": "$response.body#/id"})
        replacements = {r["target"]: r["value"] for r in steps["createQuote"]["requestBody"]["replacements"]}
        self.assertEqual(replacements, {"/customerId": "$inputs.customerId", "/lines/0/sku": "$inputs.lines_0_sku",
                                        "/lines/0/qty": "$inputs.lines_0_qty"})
        self.assertEqual(steps["createQuote"]["requestBody"]["payload"], {"customerId": None, "lines": [{"sku": None, "qty": None}]})
        customer = {p["name"]: p for p in steps["getCustomer"]["parameters"]}
        self.assertEqual(customer["id"]["value"], "$inputs.customerId")
        self.assertEqual(customer["ref"]["x-greenapi-candidate"]["confidence"], "low")
        self.assertEqual(generated.inputs, {"customerId": "C-0001", "lines_0_qty": 2, "lines_0_sku": "P-001"})
        self.assertTrue(any("'ref'" in warning for warning in generated.warnings))
        text = yaml.safe_dump(generated.document)
        for captured in ("D-000042", "Ana Example", "241.5", "AB12", "hmac:"):
            self.assertNotIn(captured, text)

    def test_output_is_deterministic_and_independent_of_the_run_key(self) -> None:
        first = yaml.safe_dump(self.generate().document, sort_keys=False)
        self.assertEqual(first, yaml.safe_dump(self.generate().document, sort_keys=False))
        with tempfile.TemporaryDirectory() as other:
            again = record_journey(Path(other), b"b" * 32)
        self.assertEqual(first, yaml.safe_dump(self.generate(again).document, sort_keys=False))
        check_text("arazzo/generated-getQuote.arazzo.yaml", first)
        check_text("arazzo/generated-getQuote.inputs.yaml", yaml.safe_dump(self.generate().inputs, sort_keys=False))

    def test_generated_workflow_replays_the_recorded_calls(self) -> None:
        generated = self.generate()
        document = build_document(generated.document, sources_override={"quotes": generated.openapi})
        service = QuoteJourneyService()
        with FakeUpstream(service) as upstream:
            runner = ArazzoRunner(document, journey="getQuote", base_urls={"quotes": upstream.base_url},
                                  policy=SafetyPolicy(allow_writes=True), sleep=lambda s: None)
            run = runner.run(inputs={**generated.inputs, "ref": "AB12"})
            self.assertEqual(run.status, "ok", run.reason)
            self.assertEqual(len(upstream.requests), 6)
            self.assertEqual(json.loads(upstream.requests[0]["body"]), INPUTS)
        self.assertEqual(service.polls, 3)

    def test_empty_recording_warns(self) -> None:
        generated = generate_workflow([], journey="empty")
        self.assertIn("no external call", generated.warnings[0])


if __name__ == "__main__":
    unittest.main()
