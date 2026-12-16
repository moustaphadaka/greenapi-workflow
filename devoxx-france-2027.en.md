# Devoxx France 2027 — Conference proposal, English adaptation (v1 draft)

> English adaptation of the Conférence proposal in [devoxx-france-2027.md](devoxx-france-2027.md), kept ready for English-language CFPs. Timings follow the Devoxx France 2027 Conference format (45 min); adjust the outline to the target event's format.
> **⚠️** marks items to confirm before submitting; remove every marker from the pasted text. Official APIGreenScore rule titles, when quoted, stay verbatim with attribution (CC BY-NC-ND).

| Field | Value |
|---|---|
| Format | Conference, 45 min including Q&A |
| Track | Architecture |
| Level | Intermediate |
| Language | English |
| Speakers | Thierno Diallo and Sébastien Degodez (AXA France) |
| Tags | green-it, api, architecture, opentelemetry, microcks, arazzo, openapi, ci-cd, sustainability |

## Title

**Green API, season 2: waste hides in your journeys, not in your endpoints**

Alternative titles:

- Your API is green. What about your journey?
- Beyond the endpoint: measuring the footprint of API journeys with OpenTelemetry, Microcks and Arazzo

## Abstract (paste-ready)

In 2026 we put our APIs on a diet: a score per endpoint, compression, field filtering, pagination, SonarQube and Spectral checks in CI. Every endpoint turned green. But is the business journey that chains them just as lean?

Waste does not show up endpoint by endpoint. It hides in call sequences and internal orchestration: an orchestrator calling the same service in a loop (N+1), duplicate calls, large responses of which only three fields are read, polling where a single event would do. Taken one by one, every endpoint is "green". The journey is not.

In this talk, we change the unit of measure to the completed business journey, as draft guidance from the Green Software Foundation recommends. And we do it without changing the code of the observed services:

- a recording proxy and the OpenTelemetry Java agent reveal external and internal calls, their size and the fields actually used;
- Microcks replaces the dependencies with mocks;
- Arazzo workflows (the OpenAPI Initiative specification for describing call sequences) are generated automatically from recorded traffic, then replayed;
- the analysis detects waste signals and links them to APIGreenScore rules where one exists. It quantifies them in calls, bytes and milliseconds, then in energy and CO₂e (as a range, with the method shown);
- before writing a line of code, we simulate the optimised version on Microcks and measure the gain;
- finally, a journey budget blocks regressions in CI.

A live end-to-end demo on an insurance quote journey, with open-source tooling.

## Key takeaways

1. Why measuring the completed journey reveals waste that a per-endpoint score cannot see.
2. How to observe external and internal calls without touching code: a recording proxy, the OpenTelemetry agent and a local Collector, with no tracing backend.
3. How to generate replayable Arazzo workflows from real traffic.
4. How to simulate an optimisation on Microcks mocks before coding it, and quantify the gain honestly.
5. How to set a journey budget in CI, documented in an ADR.

## Outline (45 min)

| Time | Section | Content |
|---|---|---|
| 0–5 min | The problem | The 2026 talk in one slide; a journey whose endpoints are all green but which still wastes resources; the completed journey as the unit of measure |
| 5–12 min | Record | Recording proxy (sizes, fields read, hashed values); OpenTelemetry Java agent → Collector → OTLP JSON files; internal call tree |
| 12–19 min | Mock and model | Microcks mocks the dependencies; Arazzo workflow generated from traffic, with data dependencies as runtime expressions |
| 19–29 min | Replay and analyse (demo) | Built-in Arazzo runner (one `traceparent` per step); per-journey metrics; signals: N+1, duplicate calls, over-fetching, polling, parallelisable sequential calls, uncompressed or uncached exchanges; links to official rules |
| 29–36 min | Simulate (demo) | Improved contract served by Microcks as a separate version; optimised call plan replayed; before/after deltas |
| 36–40 min | Gate in CI (demo) | Journey budget, `journey_budget` ADR, a pipeline that fails then passes |
| 40–45 min | Limits, outlook and Q&A | Bytes-to-energy is an approximation; what the framework lacks (N+1, batching, parallel calls); outlook: checking an orchestration against an Arazzo workflow in Microcks 2.0 (in development); Q&A |

## Demo storyline

A Spring Boot orchestrator (⚠️ proposed stack, to confirm) serves an insurance quote journey. It calls several dependencies mocked by Microcks and a local database.

1. Baseline: the journey runs once through the recorder. The report shows internal calls, bytes exchanged and the call tree.
2. The generated Arazzo workflow is shown, then replayed.
3. Signals appear: N+1 HTTP calls, a duplicate call, an oversized response, status polling.
4. Simulation: Microcks serves an optimised version of the contract (field filtering, a batch endpoint). The optimised plan is replayed and the delta is shown.
5. CI gate: the baseline pull request exceeds the journey budget and fails; the fixed version passes.

Fallback: pre-generated reports, labelled as such on screen.

## Notes for the committee

- Sequel to our Devoxx France 2026 Tools-in-Action "Green Architecture : moins de gras, plus d'impact, plus d'efficacité !" (https://m.devoxx.com/events/devoxxfr2026/talks/51626/green-architecture-moins-de-gras-plus-dimpact-plus-defficacit-), which covered per-endpoint scoring. Nothing from 2026 is replayed.
- The two speakers cover both sides of the topic: Green API analysis, presented by Thierno Diallo at Devoxx France 2026, and Arazzo support in Microcks, to which Sébastien Degodez contributes. If Microcks 2.0 ships before the event, the demo also shows a journey checked in a Microcks session; otherwise it runs entirely on Microcks 1.16.
- To our knowledge, after scoped searches in December 2026, no open-source tool generates Arazzo workflows from traffic. ⚠️ Re-check the week of submission.
- Method: physical metrics first; energy and CO₂e as a range, an SCI-inspired operational estimate that excludes embodied emissions.
- Repository: ⚠️ public link to confirm. Feasibility spike evidence, with no business data: ⚠️ attach after the spike.

## Speakers

### Thierno Diallo — AXA France

Thierno Diallo is ⚠️ [job title] at AXA France, where he works on API eco-design and the Green API Score analyzer ⚠️ [scope to confirm]. In 2026 he co-presented the Tools-in-Action "Green Architecture : moins de gras, plus d'impact, plus d'efficacité !" at Devoxx France, on measuring the footprint of APIs endpoint by endpoint.

### Sébastien Degodez — AXA France

Sébastien Degodez is ⚠️ [job title] at AXA France. A Microcks contributor, he is building Arazzo workflow support for Microcks 2.0. He also published a demo that replays an insurance journey with Microcks and Arazzo.
