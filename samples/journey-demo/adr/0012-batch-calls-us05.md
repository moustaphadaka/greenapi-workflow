---
adr: 0012
title: Batch dependency calls instead of calling once per item (US05)
status: accepted
date: 2027-01-15
green_rules: [US05]
verifies:
  - kind: journey_budget
    journey: getQuote
    forbid: [n_plus_one]
---

# 0012 — Batch dependency calls (no N+1 between services)

## Context

An orchestrator that loops over the lines of a request and calls a
dependency once per line (`GET /tarifs/{id}` N times) multiplies round trips,
headers and server work by N. APIGreenScore rule US05, "Choose the correct API
based on use case", is the closest official rule; the N+1 pattern itself is
detected by greenapi as an analyzer extension.

## Decision

- When a journey needs several items of the same resource, the dependency
  exposes a **batch operation** (for example `POST /tarifs/batch` with the list
  of ids) and the orchestrator calls it once.
- Contracts declare the batch operation with examples, so it can be simulated
  in Microcks before code changes (`greenapi simulate`).
- The `journey_budget` check forbids the `n_plus_one` signal at high
  confidence on every journey.

## Consequences

- Calls drop from N to 1 for the loop; bytes drop by the repeated headers.
- The batch endpoint must bound its input size (pagination of the ids).
- Verified by greenapi on each run; without journey data this ADR is reported
  as not verified.
