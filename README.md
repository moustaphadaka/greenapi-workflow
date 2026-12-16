# GreenAPI Journey

**GreenAPI measures and helps reduce the resource cost of complete API business journeys—not just individual endpoints.** It is designed to record a journey, observe its internal and external calls, find waste such as N+1 calls or over-fetching, simulate improvements against mocks, and enforce a journey budget in CI.

> **Project status:** foundational CLI, configuration, plugin, and report contracts are in place. The end-to-end capture, analysis, simulation, and CI stages are still being implemented; the diagrams below describe the intended architecture.

## The idea in one diagram

```mermaid
flowchart LR
    journey["Business journey"] --> observe["Record calls and traces"]
    observe --> model["Model and replay with Arazzo"]
    model --> analyze["Measure calls, bytes, latency"]
    analyze --> simulate["Try an optimized plan on mocks"]
    simulate --> gate["Enforce journey budgets in CI"]
    gate --> report["Report and dashboard"]
```

The key change is the unit of measurement: a journey can be wasteful even when every endpoint looks efficient on its own.

## Intended architecture

```mermaid
flowchart LR
    runner["Arazzo runner"] --> ingress["Recording proxy"]
    ingress --> app["Observed API / orchestrator"]
    app --> egress["Recording proxy"]
    egress --> mocks["Microcks dependency mocks"]
    app --> agent["OpenTelemetry Java agent"]
    agent --> collector["Local Collector"]
    ingress --> evidence["HAR observations"]
    egress --> evidence
    collector --> evidence
    mocks --> evidence
    evidence --> analyzer["GreenAPI journey analysis"]
    analyzer --> report["Run report and dashboard"]
    analyzer --> ci["CI budget gate"]
```

The intended workflow runs locally: the proxy captures exchanges, the OpenTelemetry Collector writes traces to files, and Microcks supplies dependency mocks. GreenAPI combines those observations into versioned run artifacts. The observed application is intended to need only URL changes and an OpenTelemetry agent—not application-code changes.

## Try the current foundation

In an activated Python 3.10+ virtual environment:

```sh
python -m pip install -e ".[dev]"
python -m greenapi --help
python -m greenapi --config tests/fixtures/greenapi.yaml config validate
python -m pytest -q
```

The `greenapi.sh` and `greenapi.cmd` launchers run the module from a checkout. Configuration supports profiles, environment and command-line overrides, schema validation, and redacted provenance. The plugin API and run/report contracts are also available for implementation of the remaining stages.

## Repository map

- `greenapi/` — CLI, configuration, plugin API, stage pipeline, schemas, and run artifacts.
- `tests/fixtures/` — sanitized OpenAPI, HAR, Arazzo, and OTLP examples; tests use an in-process fake HTTP server.
- `devoxx-green-journey-tool-plan.md` — implementation plan, requirements, dependencies, and acceptance evidence.
- `01-endpoint-vs-parcours.svg`, `02-workflow-analyse.svg`, `03-architecture.svg` — French visual explanations prepared for the Devoxx proposals.

See the [implementation plan](devoxx-green-journey-tool-plan.md) for planned capabilities, decisions, and known feasibility dependencies.
