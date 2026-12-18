"""Synthetic replay sessions for analysis tests: runner runs plus recorder entries.

Entries are produced by the real :class:`EntryBuilder`, so tests see exactly
what the recorder writes (hashes only, no captured values).
"""

from __future__ import annotations

import gzip
import json
from typing import Any, Iterable

from greenapi.har import EntryBuilder, Exchange
from greenapi.safety import KeyedHasher, PathTemplater, SafetyPolicy, ValueDictionary

TEMPLATES = (
    "/devis",
    "/devis/{quoteId}",
    "/clients/{clientId}",
    "/tarifs/{productId}",
    "/tarifs/batch",
    "/stock/{sku}",
    "/statut/{quoteId}",
)


class StepBuilder:
    def __init__(self, run: "RunBuilder", step_id: str, method: str, path: str) -> None:
        self.run = run
        self.step_id = step_id
        self.method = method
        self.path = path
        self.start = run.journey.clock
        run.journey.clock += 0.002

    def call(
        self,
        service: str,
        method: str,
        path: str,
        *,
        response: Any = None,
        status: int = 200,
        mode: str = "mock",
        duration_s: float = 0.010,
        gap_s: float = 0.001,
        request_headers: Iterable[tuple[str, str]] = (),
        response_headers: Iterable[tuple[str, str]] = (),
        compress: bool = False,
        body: Any = None,
        propagate: bool | str | None = None,
    ) -> dict[str, Any]:
        journey = self.run.journey
        journey.clock += gap_s
        start = journey.clock
        journey.clock += duration_s
        payload = json.dumps(response).encode("utf-8") if response is not None else b""
        headers = [("Content-Type", "application/json"), *response_headers]
        wire = payload
        if compress and payload:
            wire = gzip.compress(payload, mtime=0)
            headers.append(("Content-Encoding", "gzip"))
        request = list(request_headers)
        propagate = self.run.propagate if propagate is None else propagate
        if propagate in (True, "traceparent"):
            client_span = journey.next_span()
            request.append(("traceparent", f"00-{self.run.trace_id}-{client_span}-01"))
        if propagate in (True, "baggage"):
            request.append(("baggage", f"greenapi.journey={journey.journey},greenapi.step={self.step_id},greenapi.run={self.run.index}"))
        request_body = json.dumps(body).encode("utf-8") if body is not None else b""
        if body is not None:
            request.append(("Content-Type", "application/json"))
        exchange = Exchange(
            method=method,
            url=f"http://127.0.0.1:9001{path}",
            request_headers=request,
            request_body=request_body,
            status=status,
            reason="OK",
            response_headers=headers,
            response_body=wire,
            decoded_response_body=payload,
            response_wire_size=len(wire),
            start=start,
            sent=start,
            first_byte=start + duration_s / 2,
            end=journey.clock,
        )
        entry = journey.builder.build(
            exchange,
            route=service,
            direction="egress",
            service=service,
            mode=mode,
            session="replay",
            seq=journey.next_seq(),
        )
        journey.entries.append(entry)
        return entry

    def end(
        self,
        *,
        status: int = 200,
        response: Any = None,
        outcome: str = "success",
        action: str | None = None,
        attempts: int = 1,
        poll_gap_s: float = 0.2,
        body: Any = None,
    ) -> None:
        journey = self.run.journey
        for index in range(attempts):
            if index:
                journey.clock += poll_gap_s
                self.start = journey.clock
            journey.clock += 0.002
            end = journey.clock
            span = journey.next_span()
            last = index == attempts - 1
            payload = json.dumps(response).encode("utf-8") if response is not None else b""
            request_body = json.dumps(body).encode("utf-8") if body is not None else b""
            exchange = Exchange(
                method=self.method,
                url=f"http://127.0.0.1:9000{self.path}",
                request_headers=[
                    ("traceparent", f"00-{self.run.trace_id}-{span}-01"),
                    ("x-greenapi-journey", journey.journey),
                    ("x-greenapi-step", self.step_id),
                    ("x-greenapi-run", str(self.run.index)),
                    *([("Content-Type", "application/json")] if body is not None else []),
                ],
                request_body=request_body,
                status=status,
                reason="OK",
                response_headers=[("Content-Type", "application/json")],
                response_body=payload,
                decoded_response_body=payload,
                response_wire_size=len(payload),
                start=self.start,
                sent=self.start,
                first_byte=end,
                end=end,
            )
            journey.entries.append(
                journey.builder.build(
                    exchange,
                    route="ingress",
                    direction="ingress",
                    service="target",
                    mode="real",
                    session="replay",
                    journey=journey.journey,
                    seq=journey.next_seq(),
                )
            )
            self.run.attempts.append(
                {
                    "step_id": self.step_id,
                    "attempt": index + 1,
                    "span_id": span,
                    "method": self.method,
                    "url_template": self.path,
                    "status": status,
                    "start_ms": round(self.start * 1000 - 0.5, 3),
                    "end_ms": round(end * 1000 + 0.5, 3),
                    "outcome": outcome if last else "failure",
                    "action": action if last else "retry",
                    "error": None,
                    "stream_events": None,
                    "request_bytes": len(request_body),
                    "response_bytes": len(payload),
                    "repeat_index": None,
                    "destination": "ingress",
                    "duration_ms": round((end - self.start) * 1000 + 1, 3),
                }
            )


class RunBuilder:
    def __init__(self, journey: "JourneyBuilder", index: int, propagate: bool | str) -> None:
        self.journey = journey
        self.index = index
        self.trace_id = f"{index + 1:032x}"
        self.propagate = propagate
        self.attempts: list[dict[str, Any]] = []
        self.status = "ok"
        self.reason = None

    def step(self, step_id: str, method: str = "POST", path: str = "/devis") -> StepBuilder:
        return StepBuilder(self, step_id, method, path)

    def end(self, status: str = "ok", reason: str | None = None) -> dict[str, Any]:
        self.status, self.reason = status, reason
        run = {
            "journey": self.journey.journey,
            "workflow_id": self.journey.journey,
            "run": self.index,
            "trace_id": self.trace_id,
            "status": status,
            "reason": reason,
            "outputs": [],
            "attempts": self.attempts,
        }
        self.journey.runs.append(run)
        self.journey.clock += 0.05
        return run


class JourneyBuilder:
    def __init__(self, journey: str = "getQuote", *, synthetic: Iterable[tuple[Any, str]] = ()) -> None:
        self.journey = journey
        self.hasher = KeyedHasher(b"k" * 32)
        self.policy = SafetyPolicy()
        self.dictionary = ValueDictionary(self.hasher)
        for value, origin in synthetic:
            self.dictionary.add(value, origin)
        self.builder = EntryBuilder(self.hasher, self.policy, templater=PathTemplater(TEMPLATES), dictionary=self.dictionary)
        self.entries: list[dict[str, Any]] = []
        self.runs: list[dict[str, Any]] = []
        self.clock = 1_800_000_000.0
        self._seq = 0
        self._span = 0

    def next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def next_span(self) -> str:
        self._span += 1
        return f"{self._span:016x}"

    def run(self, *, propagate: bool | str = True) -> RunBuilder:
        return RunBuilder(self, len(self.runs), propagate)


def quote_journey(
    builder: JourneyBuilder | None = None,
    *,
    runs: int = 2,
    products: int = 4,
    propagate: bool | str = True,
    compress: bool = False,
    fields: bool = False,
    batch: bool = False,
) -> JourneyBuilder:
    """The demo shape: customer lookup, N+1 pricing, a duplicate stock call, status polling."""

    builder = builder or JourneyBuilder()
    for _ in range(runs):
        run = builder.run(propagate=propagate)
        step = run.step("createQuote", "POST", "/devis")
        step.call(
            "customers",
            "GET",
            "/clients/C-0001",
            response={"id": "C-0001", "name": "Synthetic Customer", "segment": "retail", "address": {"city": "Lille", "zip": "59000"}, "loyalty": 3},
        )
        skus = [f"P-{index:03d}" for index in range(1, products + 1)]
        if batch:
            step.call(
                "pricing",
                "POST",
                "/tarifs/batch",
                body={"ids": skus},
                response=[{"productId": sku, "price": 10.5 + index} for index, sku in enumerate(skus)],
            )
        else:
            for index, sku in enumerate(skus):
                document = {"productId": sku, "price": 10.5 + index}
                if not fields:
                    document.update(
                        {
                            "label": f"Synthetic product {sku}",
                            "description": "A synthetic product used by the demo journey " * 3,
                            "currency": "EUR",
                            "warehouse": {"code": "W-01", "aisle": "A-12", "shelf": "S-3"},
                            "updatedAt": "2027-01-01T00:00:00Z",
                        }
                    )
                step.call(
                    "pricing",
                    "GET",
                    f"/tarifs/{sku}" + ("?fields=productId,price" if fields else ""),
                    response=document,
                    request_headers=[("Accept-Encoding", "gzip")] if compress else [],
                    compress=compress,
                )
        for _ in range(1 if batch else 2):
            step.call("stock", "GET", "/stock/P-001", response={"sku": "P-001", "available": 12, "warehouse": "W-01"})
        step.end(status=201, response={"quoteId": "Q-000001", "total": 52.0, "customer": "C-0001", "prices": [10.5 + index for index in range(products)]})
        status = run.step("waitQuote", "GET", "/statut/Q-000001")
        status.end(status=200, response={"quoteId": "Q-000001", "state": "READY"}, attempts=3, action="end")
        run.end()
    return builder
