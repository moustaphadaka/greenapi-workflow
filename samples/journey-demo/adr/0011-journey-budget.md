---
adr: 0011
title: Journey budget verified by greenapi (calls, bytes, forbidden signals)
status: accepted
date: 2027-01-15
green_rules: [US05, DE02, DE03, DE08, AR01]
verifies:
  - kind: journey_budget
    journey: getQuote
    max_calls: 10
    max_wire_kb: 100
    forbid: [n_plus_one, duplicate_call]
---

# 0011 — Journey budget verified by greenapi

## Context

Each endpoint can score well on its own while the journey that chains them
calls dependencies in a loop, fetches the same data twice or transfers fields
nobody uses. The season-1 score measures endpoints one by one; it cannot see
those flows.

## Decision

Every business journey we care about has a **budget**, checked on each pull
request by `greenapi run --profile ci`:

- at most `max_calls` HTTP calls (external and internal) per completed journey;
- at most `max_wire_kb` kilobytes (decimal, 1 kB = 1000 bytes) on the wire;
- none of the `forbid` signal kinds at high confidence.

Timing-based limits (`max_latency_ms`, `max_carbon_g`) stay advisory in CI
unless `budgets.<journey>.enforce_timing` is true, because shared runners make
time noisy.

## Consequences

- A regression in the flow fails the build with exit code 3, even when every
  endpoint is still green.
- **Verified** by the `journey_budget` checker with the run's
  `journeys-report.json`; the season-1 analyzer alone has no journey data and
  reports this ADR as *not verified* (neither passed nor failed).
- Adjust the numbers to your journeys; `"*"` applies the budget to every
  journey of the report.
