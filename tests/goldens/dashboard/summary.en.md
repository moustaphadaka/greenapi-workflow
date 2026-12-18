# greenapi dashboard · quote-orchestrator

Run: `20261218-090000-demo` · Profile: demo

## Verdict

**✖ failed — Exit code 3 (budget, regression or failed journey)**

Reasons:

- ADR 11 (0011-journey-budget.md) failed (journey check).
- ADR 12 (0012-batch-calls-us05.md) failed (journey check).
- Journey getQuote: max_calls failed (calls 12 > 10).
- Journey getQuote: max_wire_kb failed (wire_kb 208.045 > 100).
- Journey getQuote: forbid failed (forbidden signal(s): n_plus_one).

Notices:

- No baseline report (missing): regression rules pass with a notice.

| Stage | Status | Message |
|---|---|---|
| `endpoints` | ✔ ok | season-1 score 57/123 (grade D, spectral skipped) |
| `record` | ✔ ok | getQuote via command: 5 external calls, 7 internal calls |
| `mock` | ✔ ok | 3 mocked dependencies in Microcks (run-scoped); recorded examples not added (safety.capture_bodies is false): mocks answer with contract examples |
| `model` | ✔ ok | getQuote: generated, 3 steps, 2 links (lint: skipped) |
| `replay` | ✔ ok | getQuote: 3/3 runs ok, 36 recorded calls |
| `analyze` | ✔ ok | getQuote: completed, 12 calls, 12 signals (traces skipped, Microcks cross-check match) |
| `simulate` | ✔ ok | getQuote: -3 calls, -202327 bytes on mocks (-98.7 %) — simulated on mocks |
| `gate` | ✔ ok | verdict failed (exit 3); budgets: failed — ADR 11 (0011-journey-budget.md) failed (journey check). |

## Endpoints against journey

- Season-1 score: **57 / 123** (Grade D, specification only) — 9 of 11 endpoint(s) green
- [Open the endpoints report (season 1)](endpoints/index.html)
- Journey getQuote: ✔ completed, 12 calls, 208 kB on the wire, budget ✖ failed

## Journey getQuote — ✔ completed

### Physical metrics

| Metric | Value |
|---|---|
| External calls | 5 |
| Dependency calls | 7 |
| SQL queries | 0 |
| Fan-out (dependency calls per external call) | 1.40 |
| Bytes on the wire | 208,045 bytes |
| Decoded bytes | 202,534 bytes |
| Journey latency | 238.1 ms |
| Exclusive time of real components | 28.24 ms |

per completed journey (mean of 3 run(s))

### Energy and CO₂e

Energy: **0.0125 Wh** (low – high range 0.0124 – 0.169 Wh) · CO₂e: **0.000514 g CO₂e** (low – high range 0.000499 – 0.0133 g CO₂e)

Calls, bytes and milliseconds come first; energy and CO₂e are derived from them, with a low – high range. See the methodology.

### Signals

| Signals | Confidence | Reference rule | Estimated savings | Recommendation |
|---|---|---|---|---|
| N+1 calls (`n_plus_one-1`) | high | US05 “Choose the correct API based on use case” (related) — analyzer extension | 2 call(s), 927 bytes, 53.70 ms | Replace the 3 calls to GET /tarifs/{produitId} on tarification with one batch call (POST /tarifs/batch). |
| Duplicate call (`duplicate_call-1`) | high | DE02 “Use Cache” (covered) | 1 call(s), 892 bytes, 31.70 ms | Reuse the first response of GET /clients/{clientId} on clients instead of calling it 2 times. |
| Over-fetching (`over_fetching-1`) | medium | US04 “Optimize queries to limit the information returned to - what is strictly necessary” (covered); DE08 “Implemented filtering mechanism to limit payload size” (covered) | 0 call(s), 534 bytes, 0 ms | Ask clients for the 4 used fields of GET /clients/{clientId} only (fields parameter). |
| Over-fetching (`over_fetching-2`) | medium | US04 “Optimize queries to limit the information returned to - what is strictly necessary” (covered); DE08 “Implemented filtering mechanism to limit payload size” (covered) | 0 call(s), 193,773 bytes, 0 ms | Ask documents for the 4 used fields of GET /documents/{dossierId} only (fields parameter). |
| Uncached exchange (`uncached_exchange-1`) | high | DE03 “Use the cache efficiently to avoid useless resources consumption” (covered) | 0 call(s), 292 bytes, 0 ms | Send If-None-Match with the stored ETag when GET /clients/{clientId} on clients is fetched again. |
| Uncached exchange (`uncached_exchange-2`) | high | DE03 “Use the cache efficiently to avoid useless resources consumption” (covered) | 0 call(s), 69 bytes, 0 ms | Send If-None-Match with the stored ETag when GET /clients/{clientId}/preferences on clients is fetched again. |
| Uncached exchange (`uncached_exchange-3`) | high | DE03 “Use the cache efficiently to avoid useless resources consumption” (covered) | 0 call(s), 133,469 bytes, 0 ms | Send If-None-Match with the stored ETag when GET /documents/{dossierId} on documents is fetched again. |
| Uncached exchange (`uncached_exchange-4`) | high | DE03 “Use the cache efficiently to avoid useless resources consumption” (covered) | 0 call(s), 137 bytes, 0 ms | Send If-None-Match with the stored ETag when GET /tarifs/{produitId} on tarification is fetched again. |
| Uncached exchange (`uncached_exchange-5`) | high | DE03 “Use the cache efficiently to avoid useless resources consumption” (covered) | 0 call(s), 122 bytes, 0 ms | Send If-None-Match with the stored ETag when GET /tarifs/{produitId} on tarification is fetched again. |
| Uncached exchange (`uncached_exchange-6`) | high | DE03 “Use the cache efficiently to avoid useless resources consumption” (covered) | 0 call(s), 119 bytes, 0 ms | Send If-None-Match with the stored ETag when GET /tarifs/{produitId} on tarification is fetched again. |
| Polling (`polling-1`) | high | AR01 “Use Event Driven Architecture” (covered) | 2 call(s), 973 bytes, 6.20 ms | Replace the 3 polls of GET /devis/{devisId}/statut with an event stream or a webhook. |
| Uncompressed exchange (`uncompressed_exchange-1`) | high | USXX “Compressed Payload” (listed, no score) | 0 call(s), 162,564 bytes, 0 ms | Send Accept-Encoding: gzip on the calls to GET /documents/{dossierId} on documents. |

Rule titles quoted verbatim, in English, from the APIGreenScore repository (CC BY-NC-ND 4.0).

### Simulation before / after (simulated on mocks)

| Metric | Before | After | Delta |
|---|---|---|---|
| Calls | 7 | 4 | −3 |
| Bytes on the wire | 205,014 bytes | 2,687 bytes | −202,327 bytes |
| Journey latency | 211.9 ms | 132.7 ms | −79.16 ms |

- 3 conditional request(s) counted as 304 Not Modified (headers only): Microcks mocks do not evaluate If-None-Match.
- Not modelled: orchestrator CPU, real database, network topology
- Projected budget (projected from simulation): ✔ would pass

### Budgets and regressions

Budget status: **✖ failed**

| Rule | Limit | Measured | Status |
|---|---|---|---|
| Maximum calls | 10 | 12 | ✖ failed |
| Maximum kB on the wire | 100 | 208.0 | ✖ failed |
| Maximum latency (ms) | 1,500 | 238.1 | ✔ passed |
| Forbidden signals | n_plus_one | n_plus_one | ✖ failed |

No baseline: regression rules pass with a notice.

## Architecture decisions (ADR)

| ADR | Title | Origin | Result |
|---|---|---|---|
| 11 (`0011-journey-budget.md`) | Journey budget verified by greenapi (calls, bytes, forbidden signals) | journey | ✖ failed |
| 12 (`0012-batch-calls-us05.md`) | Batch dependency calls instead of calling once per item (US05) | journey | ✖ failed |

## Methodology and provenance

- Functional unit: completed journey. The completed-journey unit follows Green Software Foundation guidance that is still a draft, not endorsed.
- Network energy intensity: 0.0590 (0.0590 – 0.810) kWh per decimal GB. value and low: Sustainable Web Design model v4, networks, operational energy intensity 0.059 kWh/GB (https://sustainablewebdesign.org/estimating-digital-emissions/); high: Sustainable Web Design model v3 (legacy), whole-system intensity 0.81 kWh/GB (https://sustainablewebdesign.org/estimating-digital-emissions-version-3); read on 2026-12-18. Unit convention: decimal GB (the v3 figure is derived from TWh per EB with SI prefixes; the v4 page states no convention, so decimal GB is assumed: a GiB reading would raise figures by about 7 %).
- Server power: 25 (12.50 – 37.50) W per busy real component. value: season-1 analyzer assumption DEFAULT_SERVER_POWER_W = 25 W; low and high are an explicit assumption of plus or minus 50 %, since no published spread is attached to that value.
- Carbon intensity of electricity: 41.22 (40.34 – 78.55) gCO2e per kWh. Ember, Yearly electricity data, France, emissions intensity of total generation (gCO2e per kWh): 2025 value; low and high are the lowest and highest yearly values from 2019 to 2025. CC BY 4.0. <https://ember-energy.org/data/yearly-electricity-data/>
- Exclusions: embodied emissions (hardware manufacturing); client devices; work inside mocked dependencies (only mock_wh_per_call); idle and baseline power of the infrastructure
- Observers: Arazzo runner ✔ ok, Recording proxy ✔ ok, OpenTelemetry traces – skipped, Microcks ✔ ok
- Microcks cross-check: ✔ match

Attributions: The "API Green Score Repository (AGSR)" is published by the API Thinking Collective (CC BY-NC-ND 4.0, <https://github.com/API-Green-Score/APIGreenScore>).

_Report generated by greenapi 0.1.0_
