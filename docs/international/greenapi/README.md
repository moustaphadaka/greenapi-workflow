# greenapi: measure the complete journey, not only the endpoint

`greenapi` records a business journey across an API and its dependencies, replays it with Microcks mocks and an Arazzo workflow, measures calls, bytes and time per completed journey, points out the flow-level waste (N+1, duplicate calls, over-fetching, polling, parallelisable sequential calls, uncompressed or uncached exchanges), simulates an improved contract before any code change, and blocks regressions in CI with a journey budget.

One command, one business journey, one verdict.

[Version française](../../greenapi/README.md)

## Quick start: the demo in one command

Requirements: Python 3.10 or later, Docker or Podman (for Microcks and the OpenTelemetry Collector), and for the Spring Boot orchestrator a JDK 17+ with Maven (without them the demo plays the same journey with a Python twin).

```sh
python -m pip install -e .
greenapi doctor            # checks Python, the container runtime, memory, ports, images
greenapi demo              # the insurance quote journey: a failing run, then the fixed one
```

`greenapi demo` uses the bundled configuration `samples/journey-demo/greenapi.yaml`. It pauses between segments when it runs in a terminal; `greenapi --non-interactive demo` runs straight through. The dashboard of each run opens from `reports/greenapi/latest.json`.

On your own API:

```sh
greenapi init              # writes a greenapi.yaml from the project's layout (Maven, Gradle, compose, OpenAPI)
greenapi doctor
greenapi run               # endpoints > record > mock > model > replay > analyze > simulate > gate
```

## Pages

| Page | Contents |
|---|---|
| [Commands](commands.md) | every command, its options and the exit codes |
| [Configuration reference](configuration.md) | every key of `greenapi.yaml`, generated from the schema |
| [Profiles](profiles.md) | `local`, `demo`, `ci`, `lab` |
| [Plugins](plugins.md) | stages, traffic sources, signal detectors, renderers |
| [Methodology](methodology.md) | how each number is computed, ranges, sources, limits |
| [Arazzo subset](arazzo.md) | what the generator writes and the runner plays |
| [CI guide](ci.md) | GitHub Actions, Azure DevOps and GitLab |
| [Season 1](season-1.md) | the endpoints stage and the season-1 analyzer |
| [Troubleshooting](troubleshooting.md) | common problems and their fix |
| [Data protection](data-protection.md) | what is kept, hashed, masked and deleted |

## What the tool does not do

* No composite score: the journey verdict is a budget (calls, bytes, latency, optional CO2e high bound, forbidden signals, regressions).
* No production traffic: it runs locally or in CI, on loopback, with synthetic data.
* No tracing backend: traces are files written by a local OpenTelemetry Collector.
* No change to the observed service's code: base URLs and a JVM flag.

## Attribution

Flow signals are linked to rules of the APIGreenScore grid when one exists; titles are quoted unchanged. The "API Green Score Repository (AGSR)" is published by the API Thinking Collective (https://github.com/API-Green-Score/APIGreenScore). Signals without an official rule are labelled "analyzer extension".
