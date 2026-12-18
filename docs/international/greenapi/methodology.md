# Methodology

[Version française](../../greenapi/methodologie.md) · [Index](README.md)

## The unit: one completed journey

Every figure is given per completed business journey, not per request. The completed-journey functional unit follows Green Software Foundation guidance that is still a draft, not endorsed: `greenapi` produces an SCI-inspired operational estimate, not an SCI score.

A journey runs `journeys[].repeat` times (3 by default); each metric is the median of its completed runs. A run that fails is reported, never averaged in.

## Physical metrics first

The report and the dashboard show these before any energy figure:

| Metric | Definition |
|---|---|
| `external_calls` | calls the client makes to the target (one per step attempt) |
| `internal_calls` | HTTP calls the target makes to its dependencies, through the recording proxy and the traces |
| `db_calls` | database calls seen in the traces (when the Java agent produces database spans) |
| `fan_out` | `internal_calls / external_calls` |
| `wire_bytes` | bytes on the wire, requests and responses, after compression |
| `decoded_bytes` | the same exchanges decompressed |
| `latency_ms` | journey duration seen by the client |
| `exclusive_ms` | time spent inside measured real components, without double counting nested calls |

Microcks' own call counters cross-check the calls seen by the proxy and the traces; a disagreement is reported as such.

## Energy and CO2e, as ranges

Energy is derived from the physical metrics, with a value, a low and a high bound for each coefficient, and each coefficient cites its source:

* network energy (Wh) = `wire_bytes` / 10^9 × `network_kwh_per_gb` × 1000;
* server energy (Wh) = time inside real components (ms) / 3,600,000 × `server_power_w`;
* mocked dependencies add energy only through `mock_wh_per_call` (0 by default);
* CO2e (g) = energy (Wh) / 1000 × `carbon_intensity_g_per_kwh`.

| Coefficient | Value | Low | High | Source |
|---|---|---|---|---|
| `network_kwh_per_gb` | 0.059 | 0.059 | 0.81 | Sustainable Web Design model v4 (networks, operational); high bound: SWD model v3, whole system |
| `server_power_w` | 25 W | 12.5 W | 37.5 W | season-1 analyzer assumption; the spread of plus or minus 50 % is an explicit assumption |
| `carbon_intensity_g_per_kwh` | none | none | none | no default: without a cited value, carbon figures are not computed and the report says why |

The demo configuration sets the carbon intensity of France from Ember's yearly electricity data (2025 value 41.224 gCO2e/kWh, range 40.337 to 78.553 over 2019 to 2025, CC BY 4.0).

### Conventions and limits

* Bytes are counted in decimal GB (10^9 bytes). The season-1 123-point model divides by 1024^3 (GiB), so for the same coefficient its figures are about 6.9 % lower; both conventions are stated wherever a figure appears.
* Bytes-based network energy is an acknowledged weak proxy: network energy does not scale linearly with bytes at the margin.
* Server energy uses the exclusive time of measured real components only (the target, real dependencies, database calls), so nothing is counted twice.
* Excluded: embodied emissions (hardware manufacturing), client devices, work inside mocked dependencies (only `mock_wh_per_call`), idle and baseline power of the infrastructure. Leaving embodied emissions out is a deviation from ISO/IEC 21031 (SCI), which requires them.
* No composite score: the verdict is a budget, and a budget on CO2e (`max_carbon_g`) is compared with the high bound.

## Signals and the official rules

Each flow signal is linked to a rule of the APIGreenScore grid when one exists, with its official title quoted unchanged; a signal without an official rule is labelled "analyzer extension".

| Signal | Rule and official title | Link | ADR template |
|---|---|---|---|
| `n_plus_one` | US05 "Choose the correct API based on use case" | related (extension) | `0012-batch-calls-us05.md` |
| `sql_n_plus_one` | Creedengo GCI72 "Avoid SQL request in loop" | related (extension) | none: fix the query loop in code |
| `duplicate_call` | DE02 "Use Cache" | covered | `0003-etag-caching-strategy.md` |
| `over_fetching` | US04 "Optimize queries to limit the information returned to - what is strictly necessary"; DE08 "Implemented filtering mechanism to limit payload size" | covered | `0005-fields-filtering-de08.md` |
| `uncached_exchange` | DE03 "Use the cache efficiently to avoid useless resources consumption" | covered | `0003-etag-caching-strategy.md` |
| `polling` | AR01 "Use Event Driven Architecture" | covered | `0007-events-over-polling-ar01.md` |
| `parallelisable_sequential` | none | analyzer extension | none: latency only |
| `uncompressed_exchange` | USXX "Compressed Payload" | listed | `0004-gzip-compression-middleware.md` |

Each signal carries a confidence (`high`, `medium`, `low`), its evidence (counts, operations, field paths, parameter names, never a captured value) and the estimated saving in calls, bytes and milliseconds. A field counts as used when its value reaches a later request or the journey's response; a field used only inside the orchestrator looks unused, so over-fetching on such a field is a known false positive, reported with medium confidence.

The SQL N+1 detector needs database spans from the Java agent; without them it says the signal could not be assessed instead of reporting nothing.

## Simulation before code

The `simulate` stage builds an optimised plan from the signals (`simulation.apply`: batch, fields, dedupe, compression, conditional GET, and events instead of polling), registers an improved contract in Microcks as a distinct version and replays the plan against it. The report shows the deltas, labelled "simulated on mocks", and the budget the plan would meet. After the fix, `greenapi compare` sets the simulation against the real run.

## Legacy labels of the season-1 analyzer

The season-1 analyzer, run unchanged by the `endpoints` stage, uses some labels with meanings other than the official grid:

* `DE01_compression` measures compression, while the official DE01 is "Prefer smallest format for exchange (JSON instead of XML)"; compression is the official "USXX : Compressed Payload".
* `US07_rate_limit`, `LO01_observability` and `DE06_delta` use the identifiers US07, LO01 and DE06 with meanings other than the official ones.
* The rules displayed as 206 (key `range_206`, partial content) and BIN01 (key `AR02_format_cbor`, binary format) have no official identifier.

Journey reports never reuse these labels: they cite the official identifiers above.

## Attribution

The "API Green Score Repository (AGSR)" is published by the API Thinking Collective: https://github.com/API-Green-Score/APIGreenScore. Its README badge states GPL v3 while its LICENCE.md states CC BY-NC-ND 4.0; until that reading is confirmed, `greenapi` quotes official titles only and redistributes no rule text. Creedengo rule GCI72: https://github.com/green-code-initiative/creedengo-rules-specifications.
