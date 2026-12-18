# GreenAPI Journey

**GreenAPI measures and helps reduce the resource cost of complete API business journeys—not just individual endpoints.** It is designed to record a journey, observe its internal and external calls, find waste such as N+1 calls or over-fetching, simulate improvements against mocks, and enforce a journey budget in CI.

> **Project status:** the `greenapi` command runs the whole pipeline (endpoints, record, mock, model, replay, analyze, simulate, gate, then the report), with the demo, the CI template, the ADR checker, the dashboard and the documentation in French and English. Everything is tested offline with in-process fakes. The paths that use real containers (Docker or Podman, Microcks, the OpenTelemetry Collector) and Windows still need the feasibility spike on real machines; see [the plan](devoxx-green-journey-tool-plan.md).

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

## Architecture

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

The workflow runs locally: the proxy captures exchanges, the OpenTelemetry Collector writes traces to files, and Microcks supplies dependency mocks. GreenAPI combines those observations into versioned run artifacts. The observed application needs only URL changes and an OpenTelemetry agent—not application-code changes.

## Quick start

In an activated Python 3.10+ virtual environment:

```sh
python -m pip install -e ".[dev]"
greenapi doctor                     # Python, container runtime, memory, ports, images
greenapi demo                       # the insurance quote journey: a failing run, then the fixed one
greenapi --non-interactive demo     # the same, without the pauses between segments
python -m pytest -q
```

On your own API: `greenapi init` writes a `greenapi.yaml`, then `greenapi run` plays the stages in order and writes `reports/greenapi/runs/<run>/` (run manifest, journey report, `summary.md`, `dashboard.html`). Global options such as `--profile`, `--non-interactive` and `--set` go before or after the command. The `greenapi.sh` and `greenapi.cmd` launchers run the module from a checkout.

Documentation: [français](docs/greenapi/README.md) · [English](docs/international/greenapi/README.md). The configuration reference is generated from the schema (`python -m greenapi.docgen --check`).

## Repository map

- `greenapi/` — CLI, configuration, plugin API, stages, observers, Arazzo engine, analysis, dashboard, schemas, and run artifacts.
- `samples/journey-demo/` — the insurance quote demo: Spring Boot orchestrator, contracts, journey, ADRs, and cue sheets.
- `templates/ci/greenapi-journeys.yml`, `templates/adr/` — the GitHub Actions template and the ADR templates, including the journey budget.
- `scripts/`, `dashboard/`, `.spectral.yml`, `green-score-threshold.json` — the season-1 endpoint analyzer, run unchanged by the `endpoints` stage.
- `docs/greenapi/`, `docs/international/greenapi/` — the documentation in French and English.
- `docs/devoxx/promises.yaml`, `scripts/check-devoxx-promises.py` — the register of the talks' promises and its checker (`--release` runs every verification).
- `publish/`, `scripts/export-public.py` — the allow-listed public export, its README, NOTICE and CI workflow. The export is refused until the licence is confirmed.
- `tests/` — unit, contract, golden, and end-to-end tests; they use in-process fakes and need no network.
- `devoxx-green-journey-tool-plan.md` — implementation plan, requirements, dependencies, and acceptance evidence.
- `01-endpoint-vs-parcours.svg`, `02-workflow-analyse.svg`, `03-architecture.svg` — French visual explanations prepared for the Devoxx proposals.

See the [implementation plan](devoxx-green-journey-tool-plan.md) for decisions and the feasibility dependencies that remain open.
