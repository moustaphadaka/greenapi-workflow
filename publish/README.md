# greenapi

**Measure the resource cost of complete API business journeys, not only of single endpoints.** `greenapi` records a journey across an API and its dependencies, replays it with Microcks mocks and an Arazzo workflow, measures calls, bytes and time per completed journey, points out the flow-level waste (N+1, duplicate calls, over-fetching, polling, parallelisable sequential calls, uncompressed or uncached exchanges), simulates an improved contract before any code change, and blocks regressions in CI with a journey budget.

**Mesurer le coût d'un parcours métier complet, pas seulement d'un endpoint.** Documentation en français : [docs/greenapi](docs/greenapi/README.md).

> Pre-release. The first public release waits for the confirmation of its licence; until then this repository carries no licence file, which means no rights are granted beyond reading it.

## Quick start

Python 3.10 or later, Docker or Podman, and for the Spring Boot demo a JDK 17+ with Maven (without them the demo uses a Python twin of the same journey):

```sh
python -m pip install -e .
greenapi doctor
greenapi demo
```

On your own API: `greenapi init`, then `greenapi run`. The [documentation](docs/international/greenapi/README.md) covers every command, the configuration reference, the profiles, the plugins, the methodology, the Arazzo subset, CI for GitHub Actions, Azure DevOps and GitLab, troubleshooting and data protection.

## Repository map

* `greenapi/`: the command line, the stages, the observers, the Arazzo engine, the analysis and the schemas.
* `samples/journey-demo/`: the insurance quote demo (Spring Boot orchestrator, contracts, journey, ADRs, cue sheets).
* `templates/ci/greenapi-journeys.yml`: the GitHub Actions template for your API; `templates/adr/`: ADR templates, including the journey budget.
* `scripts/`, `dashboard/`, `.spectral.yml`, `green-score-threshold.json`: the season-1 endpoint analyzer, run unchanged by the `endpoints` stage.
* `tests/`: unit, contract and end-to-end tests (in-process fakes; the demo job of the CI uses real containers).

## Data protection

Only the structure of the exchanges and keyed hashes of the values are kept; the hashing key exists only in memory during a run. Everything runs locally on loopback with synthetic data. See [data protection](docs/international/greenapi/data-protection.md).

## Credits

Third-party components and attributions are listed in [NOTICE.md](NOTICE.md). Flow signals cite the titles of the APIGreenScore grid unchanged: The "API Green Score Repository (AGSR)" is published by the API Thinking Collective.
