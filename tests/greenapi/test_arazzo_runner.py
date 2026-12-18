from __future__ import annotations

import itertools
import json
import threading
import time
import unittest

from greenapi.arazzo.model import build_document
from greenapi.arazzo.runner import ArazzoRunner
from greenapi.safety import SafetyError, SafetyPolicy

from tests.greenapi.fakes import FakeUpstream

QUOTE_API = {
    "openapi": "3.0.3",
    "info": {"title": "Quote API", "version": "1.0.0"},
    "paths": {
        "/devis": {"post": {"operationId": "createQuote", "responses": {"201": {"description": "created"}}}},
        "/devis/{id}": {"get": {"operationId": "getQuote", "responses": {"200": {"description": "ok"}}}},
        "/devis/{id}/statut": {"get": {"operationId": "getQuoteStatus", "responses": {"200": {"description": "ok"}}}},
        "/devis/{id}/events": {"get": {"operationId": "streamQuoteEvents", "responses": {"200": {"description": "ok"}}}},
        "/slow": {"get": {"operationId": "slow", "responses": {"200": {"description": "ok"}}}},
    },
}


class QuoteService:
    def __init__(self, ready_after: int = 2) -> None:
        self.ready_after = ready_after
        self.polls = 0
        self.lock = threading.Lock()

    def __call__(self, method, path, headers, body):
        if method == "POST" and path == "/devis":
            return 201, {"Content-Type": "application/json"}, json.dumps({"id": "D-000042", "statut": "EN_COURS"}).encode()
        if path == "/devis/D-000042/statut":
            with self.lock:
                self.polls += 1
                statut = "PRET" if self.polls > self.ready_after else "EN_COURS"
            return 200, {"Content-Type": "application/json"}, json.dumps({"statut": statut}).encode()
        if path == "/devis/D-000042/events":
            def events():
                for statut in ("EN_COURS", "EN_COURS", "PRET", "ARCHIVE"):
                    yield f"data: {json.dumps({'statut': statut})}\n\n".encode()
                    yield b"__sleep__"
            return 200, {"Content-Type": "text/event-stream"}, events()
        if path == "/devis/D-000042":
            return 200, {"Content-Type": "application/json"}, json.dumps({"id": "D-000042", "total": 241}).encode()
        if path == "/slow":
            time.sleep(1.0)
            return 200, {"Content-Type": "application/json"}, b"{}"
        return 404, {"Content-Type": "application/json"}, b"{}"


def workflow(steps, **extra):
    return {
        "arazzo": "1.1.0",
        "info": {"title": "t", "version": "1"},
        "sourceDescriptions": [{"name": "quotes", "url": "quotes.yaml", "type": "openapi"}],
        "workflows": [{"workflowId": "getQuote", "steps": steps, **extra}],
    }


CREATE = {
    "stepId": "createQuote", "operationId": "createQuote",
    "requestBody": {"contentType": "application/json", "payload": {"customerId": None},
                    "replacements": [{"target": "/customerId", "value": "$inputs.customerId"}]},
    "successCriteria": [{"condition": "$statusCode == 201"}],
    "outputs": {"quoteId": "$response.body#/id"},
}
POLL = {
    "stepId": "waitReady", "operationId": "getQuoteStatus",
    "parameters": [{"name": "id", "in": "path", "value": "$steps.createQuote.outputs.quoteId"}],
    "successCriteria": [{"condition": "$statusCode == 200"}, {"condition": "$response.body#/statut == 'PRET'"}],
    "onFailure": [{"name": "poll", "type": "retry", "retryAfter": 0, "retryLimit": 5}],
}
GET = {
    "stepId": "getQuote", "operationId": "getQuote",
    "parameters": [{"name": "id", "in": "path", "value": "$steps.createQuote.outputs.quoteId"}],
    "successCriteria": [{"condition": "$statusCode == 200"}],
    "outputs": {"total": "$response.body#/total"},
}


class RunnerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.service = QuoteService()
        self.upstream = FakeUpstream(self.service).__enter__()
        self.addCleanup(self.upstream.__exit__, None, None, None)
        self.counter = itertools.count(1)

    def ids(self, size: int) -> str:
        return f"{next(self.counter):0{size * 2}x}"

    def runner(self, data, *, policy=None, base=None, safety_urls=None) -> ArazzoRunner:
        document = build_document(data, sources_override={"quotes": QUOTE_API})
        return ArazzoRunner(
            document, journey="getQuote", base_urls={"quotes": base or self.upstream.base_url},
            policy=policy or SafetyPolicy(allow_writes=True), safety_urls=safety_urls, ids=self.ids,
            sleep=lambda s: None,
        )

    def test_runs_steps_with_outputs_and_trace_context(self) -> None:
        run = self.runner(workflow([CREATE, POLL, GET], outputs={"total": "$steps.getQuote.outputs.total"})).run(
            inputs={"customerId": "C-0001"}, run_index=2)
        self.assertEqual(run.status, "ok", run.reason)
        self.assertEqual(run.outputs, ["total"])
        self.assertEqual([a.step_id for a in run.attempts], ["createQuote", "waitReady", "waitReady", "waitReady", "getQuote"])
        self.assertEqual([a.action for a in run.attempts], ["next", "retry", "retry", "next", "next"])
        requests = self.upstream.requests
        self.assertEqual(json.loads(requests[0]["body"]), {"customerId": "C-0001"})
        traceparents = [r["headers"]["traceparent"] for r in requests]
        self.assertEqual({t.split("-")[1] for t in traceparents}, {run.trace_id})
        self.assertEqual(len({t.split("-")[2] for t in traceparents}), len(requests))
        self.assertEqual(requests[1]["headers"]["x-greenapi-step"], "waitReady")
        self.assertEqual(requests[1]["headers"]["x-greenapi-journey"], "getQuote")
        self.assertEqual(requests[1]["headers"]["x-greenapi-run"], "2")
        self.assertIn("greenapi.step=waitReady", requests[1]["headers"]["baggage"])
        self.assertEqual(run.step_spans()["waitReady"], [t.split("-")[2] for t in traceparents[1:4]])
        dumped = json.dumps(run.to_json())
        for value in ("D-000042", "C-0001", "241"):
            self.assertNotIn(value, dumped)
        self.assertIn("/devis/{id}/statut", dumped)

    def test_retry_limit_and_criteria_failure(self) -> None:
        self.service.ready_after = 50
        run = self.runner(workflow([CREATE, POLL])).run(inputs={"customerId": "C-1"})
        self.assertEqual(run.status, "failed")
        self.assertIn("after 5 retries", run.reason)
        self.assertEqual(len([a for a in run.attempts if a.step_id == "waitReady"]), 6)
        failing = dict(GET, successCriteria=[{"condition": "$statusCode == 201"}])
        run = self.runner(workflow([CREATE, failing])).run(inputs={"customerId": "C-1"})
        self.assertEqual(run.status, "failed")
        self.assertIn("getQuote", run.reason)

    def test_goto_and_end_actions(self) -> None:
        check = {
            "stepId": "checkStatus", "operationId": "getQuoteStatus",
            "parameters": [{"name": "id", "in": "path", "value": "$steps.createQuote.outputs.quoteId"}],
            "successCriteria": [{"condition": "$statusCode == 200"}],
            "onSuccess": [
                {"name": "again", "type": "goto", "stepId": "checkStatus",
                 "criteria": [{"condition": "$response.body#/statut == 'EN_COURS'"}]},
                {"name": "done", "type": "end", "criteria": [{"condition": "$response.body#/statut == 'PRET'"}]},
            ],
        }
        run = self.runner(workflow([CREATE, check, GET])).run(inputs={"customerId": "C-1"})
        self.assertEqual(run.status, "ok", run.reason)
        self.assertEqual([a.action for a in run.attempts], ["next", "goto:checkStatus", "goto:checkStatus", "end"])
        self.assertNotIn("getQuote", [a.step_id for a in run.attempts])

    def test_depends_on_orders_steps(self) -> None:
        get_first = dict(GET, dependsOn=["createQuote"])
        run = self.runner(workflow([get_first, CREATE])).run(inputs={"customerId": "C-1"})
        self.assertEqual(run.status, "ok", run.reason)
        self.assertEqual([a.step_id for a in run.attempts], ["createQuote", "getQuote"])

    def test_step_timeout(self) -> None:
        slow = {"stepId": "slow", "operationId": "slow", "timeout": 200}
        started = time.monotonic()
        run = self.runner(workflow([slow])).run()
        self.assertLess(time.monotonic() - started, 0.9)
        self.assertEqual(run.status, "failed")
        self.assertEqual(run.attempts[0].outcome, "timeout")

    def test_event_stream_wait_replaces_polling(self) -> None:
        stream = {
            "stepId": "waitEvent", "operationId": "streamQuoteEvents",
            "parameters": [{"name": "id", "in": "path", "value": "$steps.createQuote.outputs.quoteId"}],
            "successCriteria": [{"condition": "$response.body#/statut == 'PRET'"}],
            "x-greenapi-stream": {"timeout": 5000},
        }
        run = self.runner(workflow([CREATE, stream, GET])).run(inputs={"customerId": "C-1"})
        self.assertEqual(run.status, "ok", run.reason)
        event_attempt = [a for a in run.attempts if a.step_id == "waitEvent"][0]
        self.assertEqual((event_attempt.outcome, event_attempt.stream_events), ("success", 3))
        self.assertEqual(self.upstream.requests[1]["headers"]["accept"], "text/event-stream")
        self.assertEqual(self.service.polls, 0)

    def test_event_stream_timeout(self) -> None:
        stream = {
            "stepId": "waitEvent", "operationId": "streamQuoteEvents",
            "parameters": [{"name": "id", "in": "path", "value": "D-000042"}],
            "successCriteria": [{"condition": "$response.body#/statut == 'JAMAIS'"}],
            "x-greenapi-stream": True, "timeout": 2000,
        }
        run = self.runner(workflow([stream])).run()
        self.assertEqual(run.status, "failed")
        self.assertIn(run.attempts[0].outcome, ("failure", "timeout"))

    def test_safe_replay_refusals(self) -> None:
        strict = SafetyPolicy(allow_hosts=("127.0.0.1",), allow_writes=False)
        with self.assertRaises(SafetyError):
            self.runner(workflow([CREATE]), policy=strict).run(inputs={"customerId": "C-1"})
        self.assertEqual(self.upstream.requests, [])
        outside = SafetyPolicy(allow_hosts=("localhost",), allow_writes=True)
        with self.assertRaises(SafetyError) as refused:
            self.runner(workflow([CREATE]), policy=outside, safety_urls={"*": "https://prod.example.org"}).run(
                inputs={"customerId": "C-1"})
        self.assertIn("prod.example.org", str(refused.exception))
        self.assertEqual(self.upstream.requests, [])
        trusted = SafetyPolicy(allow_hosts=(), allow_writes=False).with_trusted(self.upstream.base_url)
        run = self.runner(workflow([CREATE]), policy=trusted).run(inputs={"customerId": "C-1"})
        self.assertEqual(run.status, "ok", run.reason)

    def test_retry_of_a_write_is_refused_with_a_reason(self) -> None:
        create = dict(CREATE, successCriteria=[{"condition": "$statusCode == 200"}],
                      onFailure=[{"name": "again", "type": "retry", "retryLimit": 3}])
        run = self.runner(workflow([create])).run(inputs={"customerId": "C-1"})
        self.assertEqual(run.status, "failed")
        self.assertIn("retry refused for non-idempotent POST", run.reason)
        self.assertEqual(len(self.upstream.requests), 1)
        self.assertEqual(run.attempts[0].action, "retry-refused")

    def test_repeat_extension_and_dry_run(self) -> None:
        repeated = {k: v for k, v in POLL.items() if k not in ("successCriteria", "onFailure")}
        repeated["x-greenapi-repeat"] = {"count": 3}
        runner = self.runner(workflow([CREATE, repeated]))
        plan = runner.plan()
        self.assertEqual([p["step"] for p in plan], ["createQuote", "waitReady"])
        self.assertEqual(plan[1]["url"], self.upstream.base_url + "/devis/{id}/statut")
        self.assertEqual(plan[1]["repeat"], 3)
        self.assertEqual(self.upstream.requests, [])
        run = runner.run(inputs={"customerId": "C-1"})
        self.assertEqual([a.repeat_index for a in run.attempts if a.step_id == "waitReady"], [1, 2, 3])
        strict_plan = self.runner(workflow([CREATE]), policy=SafetyPolicy(allow_writes=False)).plan()
        self.assertIn("allow_writes", strict_plan[0]["refused"])


if __name__ == "__main__":
    unittest.main()
