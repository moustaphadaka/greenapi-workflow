# CI guide

[Version française](../../greenapi/ci.md) · [Index](README.md)

In CI, `greenapi` runs the `ci` profile: it starts its own run-scoped Microcks and OpenTelemetry Collector on loopback, records and replays each journey, evaluates the journey budgets and fails the job on the verdict. The pipeline needs a container runtime (Docker on the hosted Linux runners), Python 3.10+, and what builds and starts the API under test.

```sh
greenapi --profile ci --non-interactive --run-dir "$TMP/greenapi" run --baseline path/to/journeys-report.json
```

The job publishes only `dashboard.html`, `journeys-report.json` and `summary.md`, never the raw recordings or traces.

## Budgets and the ADR

A budget per journey lives in `greenapi.yaml` and is documented by the ADR template `templates/adr/0011-journey-budget.md`:

```yaml
budgets:
  getQuote:
    max_calls: 10          # internal calls per completed journey
    max_wire_kb: 100
    max_latency_ms: 1500
    forbid: [n_plus_one]   # signals at or above analysis.min_confidence
    regression:            # against the baseline, in percent
      calls_pct: 0
      wire_bytes_pct: 5
```

`max_carbon_g` is also accepted and compared with the high bound of the CO2e range; `regression` accepts `calls_pct`, `wire_bytes_pct`, `latency_ms_pct`, `carbon_g_pct` and `db_calls_pct`.

* Time is noisy on shared runners: in the `ci` and `lab` profiles the latency and carbon rules are advisory (reported, never failing) unless the budget sets `enforce_timing: true`. Calls and bytes always count.
* Without a baseline, the regression rules pass with a notice; in strict mode (the `ci` profile) the run is then incomplete, exit 4, unless `ci.allow_no_baseline` is true.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | every budget passed |
| 1 | an endpoint score below `endpoints.min_score` |
| 2 | an ADR deviation |
| 3 | a journey budget exceeded, a regression, or a failed journey |
| 4 | incomplete observation (strict in the `ci` profile) |
| 5 | invalid input |
| 6 | environment problem |

## GitHub Actions

Copy `templates/ci/greenapi-journeys.yml` to `.github/workflows/` of the API's repository and edit its two marked places: how to install a pinned `greenapi`, and how to build the API. The template:

* runs on `pull_request` (never `pull_request_target`), with read-only permissions and no secret;
* pins every action by commit SHA, with the version in a comment, from `versions.lock.json`;
* caches the pinned images and the Java agent as an offline bundle keyed on the lock file;
* takes the baseline from a committed file or from the latest artefact of the default branch;
* appends `summary.md` to the job summary and fails on the verdict.

The `ci` profile keeps `safety.allow_writes` false: a journey with POST, PUT, PATCH or DELETE steps against the API started by the job needs `safety: {allow_writes: true}` in `greenapi.yaml`, a decision of the repository.

## Azure DevOps

```yaml
# azure-pipelines.yml (excerpt)
pool:
  vmImage: ubuntu-24.04
steps:
  - task: UsePythonVersion@0
    inputs: {versionSpec: "3.12"}
  - script: python -m pip install "$(GREENAPI_SPEC)"
    displayName: Install a pinned greenapi
  - script: ./mvnw -B -ntp -DskipTests package
    displayName: Build the API under test
  - script: |
      set +e
      greenapi --profile ci --non-interactive --run-dir "$(Agent.TempDirectory)/greenapi" run
      echo "##vso[task.setvariable variable=GREENAPI_EXIT]$?"
    displayName: greenapi run --profile ci
  - script: |
      run=$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["path"])' "$(Agent.TempDirectory)/greenapi/latest.json")
      mkdir -p "$(Build.ArtifactStagingDirectory)/greenapi"
      cp "$(Agent.TempDirectory)/greenapi/$run"/{dashboard.html,journeys-report.json,summary.md} "$(Build.ArtifactStagingDirectory)/greenapi/"
    condition: always()
    displayName: Collect the restitution files
  - publish: $(Build.ArtifactStagingDirectory)/greenapi
    artifact: greenapi-journeys
    condition: always()
  - script: exit $(GREENAPI_EXIT)
    displayName: Verdict
```

## GitLab CI

```yaml
greenapi-journeys:
  image: python:3.12-slim
  services: [docker:dind]       # or a runner with Docker or Podman
  variables:
    DOCKER_HOST: tcp://docker:2375
  script:
    - python -m pip install "$GREENAPI_SPEC"
    - ./mvnw -B -ntp -DskipTests package
    - greenapi --profile ci --non-interactive --run-dir greenapi-out run || code=$?
    - run=$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["path"])' greenapi-out/latest.json)
    - mkdir -p greenapi-artefacts && cp greenapi-out/$run/{dashboard.html,journeys-report.json,summary.md} greenapi-artefacts/
    - exit ${code:-0}
  artifacts:
    when: always
    paths: [greenapi-artefacts/]
```

With Docker-in-Docker, the services are reached through the `docker` host rather than loopback: check that host with `greenapi doctor` and list it in `safety.allow_hosts` only if that is what you intend. A runner with a local Docker or Podman keeps everything on loopback.

The Azure DevOps and GitLab snippets are starting points written from the GitHub template; they are not exercised by this repository's tests.
