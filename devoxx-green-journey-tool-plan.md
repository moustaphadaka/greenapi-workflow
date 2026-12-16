<!-- markdownlint-disable-file -->
# RPI Plan: Devoxx France 2027 journey analysis tool and its ecosystem (APIGreenScore, Microcks, Arazzo)

## Task Metadata

* Task ID: GJA-001
* Task slug: devoxx-green-journey-tool
* Plan date: 2026-12-16

## Executive Summary

* Bottom line: build the tool that the three Devoxx France 2027 proposals promise, as one command (`greenapi`) that is opinionated, journey-oriented and plugin-oriented (D1), configured by one `greenapi.yaml`. In a fixed order it scores the endpoints with the unchanged season-1 analyzer (D2), records a business journey without code change, mocks its dependencies with Microcks, generates and replays an Arazzo workflow, analyses the journey, simulates the optimised contract before any code change, gates the journey budget in CI, and restitutes every run in a self-contained bilingual dashboard with run history and comparison (D3). Around it: a Spring Boot demo (D4), CI templates, an offline Lab kit, bilingual docs, a script-checked promise register and a new public GitHub repository fed by a safe export (D5).
* Why this matters: every sentence of the CFP becomes a commitment on stage; each of the 36 promises (PRM-01 to PRM-36) is traced to requirements and owning tasks, and P12-T03 attaches a verification to each, so the talks stay honest and the live demo is robust.
* Planning result: complete and ready for implementation; 14 phases and 52 tasks; D1 to D5 and D10 answered on 2026-12-16; D6 to D9 are planner proposals the user can override; the independent critique returned Revise with 65 findings (1 Critical, 15 High), all resolved in this plan (see Critique Disposition).
* Confidence and uncertainty: high on the architecture and on the codebase facts (research DGF-001, re-read on 2026-12-16); medium on Microcks runtime details, database spans, container networking and memory on an 8 GB laptop, which P01 verifies before the CFP closes; the calendar stays the main risk: about 75 person-days on the demo-critical path before mid-March, with the capacity the user confirmed (D10) and an end-of-February go or no-go.

### What You May Not Know

* **The CFP closes on 10 January 2027 and its final wording still waits for the feasibility spike** (SQL N+1 from database spans, Microcks counters, header capture), so the spike is scheduled first.
* **The committee note promises a demo of the journey extension by mid-March 2027 and a promise matrix checked by script before the event**; both are milestones of this plan.
* **This plan supersedes the tool phases of DGF-001** (P01 and P03 to P09) and reuses its research, decisions and critique dispositions; DGF-001 keeps the CFP track (P02).
* **The repository lives on an internal Azure DevOps** (`dev.azure.com/axafrance/GreenIT`) and contains AXA-internal parts, while the Tools-in-Action promises "un dépôt prêt à cloner" and the Conférence "un outillage open source".
* **The simulation cannot change the orchestrator without code**: it replays the dependency call plan directly against Microcks (contract v1 against optimised v2) and must be labelled "simulated on mocks".
* **The demo's endpoints must score green one by one** (diagram 1), so uncompressed or uncached exchanges are detected on the orchestrator's outgoing calls, not on its public endpoints; this corrects DGF-001 P08-T01.
* **The season-1 analyzer measures POST, PUT, PATCH and DELETE by default** (`--methods` defaults to `get,post,put,patch,delete` although its help says `get`), so the endpoints stage must pass `--methods get`.
* **By default (without `--skip-dashboard`) the season-1 analyzer rewrites `dashboard/index.html` at the repository root**, and it uses exit code 1 both for a low score and for errors; the endpoints stage passes `--skip-dashboard`, renders into the run folder and reads the report to tell the two apart.
* **An accepted ADR with an unknown `kind` fails today** ("Checker inconnu"), so the `journey_budget` checker must exist before anyone writes such an ADR.
* **This repository's history must not be published**: files tracked under `reports/` describe internal APIs, which is why the public repository is fed by an allow-list export (D5).
* **The Lab promises "Docker ou Podman"**, so Podman is a first-class runtime in every check and test, not a nicety.
* **The season-1 analyzer installs Spectral on the fly** (`npx` or `npm install -g`) when it is missing, and reads its token only from `--bearer`; the endpoints stage therefore passes `--skip-spectral` and injects the token inside a bootstrap child, keeping the analyzer unchanged.
* **Diagram 2 shows "PR acceptée" after a simulated correction**: the tool shows a labelled projected budget for the optimised contract, while CI passes only after the real fix; the CFP track should reword the diagram (follow-up item).

## Phase Checklist

### After

```mermaid
flowchart LR
    accTitle: After: one greenapi command scores endpoints, observes, replays, analyses, simulates, gates and restitutes a business journey
    accDescr: The greenapi CLI scores endpoints with the unchanged season-1 analyzer, starts observers around the demo orchestrator, replays Arazzo journeys, analyses the run with ADR checks and renders a dashboard, while Microcks mocks the dependencies and the Collector writes trace files.
    subgraph pkg["`<code>greenapi/</code>
    new folder · P02`"]
        cli["`**<code>greenapi</code> CLI and configuration**
        runs the stages in a fixed order
        new · P02, P10`"]
        obs["`**observers**
        record, mock and trace without code change
        new · P04, P07, P14`"]
        arz["`**Arazzo engine**
        generates and replays journeys
        new · P05`"]
        ana["`**analysis and gate**
        signals, footprint, simulation, verdict
        new · P06, P07, P08`"]
        dash["`**dashboard**
        restitutes and compares runs
        new · P09`"]
    end
    subgraph scr["`<code>scripts/</code>`"]
        s1["`<code>green-api-auto-discover.py</code>`"]
        adr["`**<code>adr_rules.py</code>**
        checks journey_budget ADRs
        changed · P08`"]
    end
    subgraph demo["`<code>samples/journey-demo/</code>
    new folder · P11`"]
        orch["`**demo orchestrator**
        shows flow anti-patterns
        new · P11`"]
    end
    microcks["`Microcks container`"]
    collector["`OpenTelemetry Collector container`"]
    eco["`**CI templates, docs, Lab kit, promise register, public export**
    describe, check and publish the tool
    new · P03, P07, P08, P12, P13`"]
    cli -->|scores endpoints with| s1
    cli -->|starts| obs
    cli -->|replays journeys with| arz
    cli -->|analyses runs with| ana
    cli -->|renders| dash
    arz -->|calls| orch
    obs -->|record calls of| orch
    obs -->|mock dependencies on| microcks
    obs -->|read trace files of| collector
    orch -->|exports traces to| collector
    ana -->|reads observations from| obs
    ana -->|evaluates ADRs with| adr
    dash -->|reads results of| ana
    eco -.->|describe and check| cli
    classDef new stroke-dasharray: 6 4,stroke-width:2px
    classDef changed stroke-width:3px
    class pkg,cli,obs,arz,ana,dash,demo,orch,eco new
    class adr changed
```

Key: arrows point from a part to what it uses; dotted arrows, tests and docs; dashed border, new; thick border, changed; each tag names the phases that make the change.

The `greenapi` CLI and its configuration (P02, P10) first score the endpoints with the unchanged season-1 analyzer, then start the observers (P04, P07 for contract variants, P14 for Microcks 2.0 sessions) that record the demo orchestrator's calls (P11), mock its dependencies on Microcks and read the Collector's trace files. The Arazzo engine (P05) replays the journey; analysis and gate (P06, P07, P08) read the observations, simulate the optimised contract and check `journey_budget` ADRs through the changed `adr_rules.py`; the dashboard (P09) restitutes and compares runs. CI templates, docs, the Lab kit, the promise register and the public export (P03, P08, P12, P13) describe, check and publish the whole.

### Calendar, milestones and cut lines

Rough planner estimates, in person-days (pd): about 102 pd in total, of which about 75 pd on the demo-critical path before mid-March; with two speakers and the holidays excluded, that path needs about 3.5 days per week per speaker from 16 December 2026, which the user confirmed (D10).

| Window | Phases | Rough effort | Milestone |
|--------|--------|--------------|-----------|
| 16 December 2026 to 7 January 2027 | P01 (time-boxed), P02 starts; AXA France answers on D5 requested by 6 January | about 8 pd | Spike evidence and pins; CFP wording fixed before the 10 January close |
| January 2027 | P02, P04, P05, P11-T01; P03 as soon as AXA France approves | about 30 pd | A journey recorded and replayed on the P11-T01 orchestrator (the P01 toy orchestrator if P11-T01 is late) |
| February 2027 | P06 to P10, P11-T02 | about 35 pd | End-of-February go or no-go (criteria below) |
| 1 to 15 March 2027 | P11-T03, P11-T04, P12-T01, P12-T03, P13-T01 | about 12 pd | PRM-29: journey demo end to end by mid-March; `v1.0.0-rc1` |
| 15 March to 6 April 2027 | P11-T05, P12-T02, P12-T04; P13-T02 to P13-T04 if the Lab is accepted (acceptance notice plus four weeks, ending by 26 March); P14 only if Microcks 2.0 is usable | about 17 pd | `v1.0.0` between 22 March and 2 April; Lab dry run |
| 7 to 9 April 2027 | Devoxx France 2027 | — | Conférence, Tools-in-Action, Hands-on Lab |

Demo-critical path, protected first and closed under its dependencies: P01; P02-T01 to P02-T05; P03-T01, P03-T02 (gated by AXA France's approval, with the fallback rule below); P04-T01 to P04-T06; P05-T01 to P05-T03; P06-T01 to P06-T04; P07-T01 to P07-T04; P08-T01 to P08-T03; P09-T01; P10-T01 to P10-T03; P11-T01 to P11-T04; P12-T03.

End-of-February go or no-go (26 February 2027, owner: user): go when, on the P11-T01 orchestrator, `greenapi run --profile demo` runs from the endpoints stage to the gate against live services, the dashboard renders, and P06-T02 detects at least the N+1, duplicate, over-fetching and polling signals. No-go route: apply the cut lines in order, switch the live stages that are not ready to labelled fallback runs, and update the committee note through the CFP track (DGF-001).

Cut lines, ordered by time saved on the demo-critical path first: recorded mocks in P04-T03 (OpenAPI examples only); the event-stream wait of P05-T03 (moved to the Lab track, since only Lab step 6 needs it); P07-T04's simulated-against-measured view (baseline-against-current only, which the regression gate needs); English dashboard texts after French; Azure DevOps and GitLab snippets in P08-T03. Then off the path: P10-T04 (the Lab's step 6 then offers only the event-stream exercise); P09-T03 (comparison through `greenapi compare` only); P05-T04; P14. If the Lab is accepted and time is short, step 6 becomes a take-home exercise with its solution branch. Every applied cut is recorded in the changes record and in the register with its affected FR, NFR and PRM IDs, the reason `cut-line` and the user's approval, and the CFP track adjusts the wording.

If the public repository is not approved by 1 March 2027, the CI pair of P11-T04 is shown from recorded runs of the `ci` profile, labelled as such, and the "ready-to-clone repository" promise (PRM-18) goes back to the user for a decision.

### Test ownership, removals and generated targets

* Test ownership: each new module's unit tests belong to the task that creates the module and are named in its Requirements; schema contract tests belong to P02-T04; season-1 regression goldens to P02-T05; demo goldens to P11-T02; end-to-end, offline, Windows and performance runs to P12-T01; promise verifications to P12-T03.
* Removals: none. No existing file, option, report field or test is removed; [scripts/check-promises-coverage.py](../../../scripts/check-promises-coverage.py) and the AXA Summit matrix stay unchanged.
* Changes to existing files are limited to: [scripts/adr_rules.py](../../../scripts/adr_rules.py) (one checker, an additive `verified` field and an optional `journeys` argument on `evaluate_adrs`), [templates/adr/README.md](../../../templates/adr/README.md) (two rows), [README.md](../../../README.md) and the docs (new sections and pages), [Dockerfile](../../../Dockerfile) (the package added, base image and Spectral pinned), [.gitignore](../../../.gitignore) (run and spike outputs). Everything else is a new file.
* Canonical targets: `greenapi/resources/greenapi.schema.json`, the report schemas, `greenapi/resources/versions.lock.json`, `docs/devoxx/promises.yaml`, the demo contracts. Generated targets: the configuration reference page (from the schema), `docs/devoxx/promises.md` (only with `--write`), every run folder, and golden files, which change only through an explicit command and a review.
* Semantic tests prove new behaviour (unit, contract, end-to-end assertions); regression tests compare season-1 outputs with the P02-T05 goldens and demo outputs with the P11-T02 goldens.
* Completion evidence per task: its checks pass (tests, or for P01 the recorded spike results), its Requirements bullets hold, and the changes record lists the commands run and their results.

<!-- rpi:phase id=P01 -->
### [ ] P01: Prove feasibility before the CFP closes

Goals:
* Verified pass or fail evidence exists for every spike-gated promise, with pinned versions, measured resources and a named fallback, early enough for the speakers to fix the CFP wording before 10 January 2027.

Dependencies:
* The user's go on this plan; the phase ends by 7 January 2027.

Changes in the map: none; the throwaway spike components and the evidence page stay outside the map.

<!-- rpi:task id=P01-T01 -->
#### [ ] P01-T01: Run the time-boxed feasibility spike

Goals:
* Pass or fail evidence exists for each P0 assumption on Microcks, OpenTelemetry, the recorder, memory and platforms, obtained with throwaway components.

Requirements:
* NFR-006, NFR-011, NFR-012, NFR-014; the register's spike-gated set (PRM-08 server-side part, PRM-09, PRM-23, PRM-30) and the conditional PRM-27; supersedes DGF-001 P01-T03 and reuses its item list.
* First step, before any output exists: add `spikes/` to [.gitignore](../../../.gitignore) and check that `git status` lists no spike output.
* Machines and versions: a speaker's Windows laptop with Docker Desktop, a Windows machine with Podman, and one macOS or Linux machine (owners named by the user at the go), JDK 17 and Maven 3.9.
* Throwaway components under `spikes/`: a toy Spring Boot 3 orchestrator on Java 17 that makes one HTTP call to a Microcks mock and one JDBC query on H2, a `curl` call carrying a `traceparent`, a minimal stdlib forwarding proxy.
* Pass or fail recorded for each item:
  * Microcks `1.16.0-native`: startup time; OpenAPI import and mock call; invocation counts through the metrics endpoint with its exact query shape and flush delay; HAR import as secondary and as primary artefact; a masked `Authorization` in an imported HAR still matches; example response headers (`ETag`, `Cache-Control`) are returned; responses are or are not compressed when `Accept-Encoding: gzip` is sent.
  * OpenTelemetry: the Collector `file` exporter writes OTLP JSON Lines to a mounted folder from Windows (Docker Desktop and Podman) and from macOS or Linux; the `curl` `traceparent` becomes the parent of the server span; client spans carry captured `content-length` and `content-encoding`; JDBC spans appear with a query-identity attribute and a parent span id.
  * Recorder: wire bytes of gzip responses match `curl --compressed` within 1 %; the propagated `traceparent` is visible on outgoing calls.
  * Resources: peak memory of Microcks, the Collector and the toy orchestrator, against the 4 GB budget of NFR-011.
  * Timing (NFR-010): start times of Microcks, the Collector and the toy orchestrator with its agent, and one recorded and replayed journey, end to end and per stage.
  * Containerised orchestrator: the toy orchestrator in a container reaches the host-run proxy on Docker Desktop (Windows), Docker Engine (Linux) and Podman; record the host name (`host.docker.internal`, `host.containers.internal`, `--add-host host-gateway`) and the proxy bind address that work; a runtime where it fails keeps JDK and Maven as the documented Lab path.
* Each failed item names its fallback and the CFP wording change: no Microcks cross-check (recorder counts only); correlation by headers and time windows; recorder sizes instead of captured headers; SQL N+1 shown with Creedengo GCI72; client-side evidence plus a local gzip estimate for compression; OpenAPI examples instead of HAR mocks.
* No payload and no business data in the evidence.

Details:
* Microcks counts are per service and version, flushed every 10 s, and ignore proxied calls (research W21); `latest` resolves to 1.14.0, so versions are pinned (research W19).
* The Collector `file` exporter is alpha, the OTLP file format is in Development and the header-capture variables are experimental (research W26, W27, W29); HTTP attributes exist in stable and legacy names (research W28).
* The tool will be Python with the standard library and PyYAML (NFR-001), so volume mounts are tested from a Python `subprocess` with Windows paths, not only from Git Bash.
* The time-box is a calendar constraint: the user decides go or no-go on each fallback.

References:
* [samples/java-spring/pom.xml](../../../samples/java-spring/pom.xml): Spring Boot 3.3.4 and Java 17 baseline for the toy orchestrator.
* [scripts/_container-runtime.sh](../../../scripts/_container-runtime.sh): Docker and Podman detection.
* [.copilot-tracking/plans/2026-12-06/devoxx-green-api-flows-plan.md](../2026-12-06/devoxx-green-api-flows-plan.md):
  * P01-T03 item list and fallbacks.
* [.copilot-tracking/research/2026-12-06/devoxx-green-api-flows-research.md](../../research/2026-12-06/devoxx-green-api-flows-research.md):
  * W19 to W23 and W26 to W29 under `### Evidence Log`.

Dependencies:
* None

<!-- rpi:task id=P01-T02 -->
#### [ ] P01-T02: Publish pinned versions and shareable spike evidence

Goals:
* A shareable evidence page and a version table exist, and the CFP track receives the exact wording changes.

Requirements:
* NFR-014; the register's spike-gated set (PRM-08 server-side part, PRM-09, PRM-23, PRM-30), each set to `spike-confirmed` or reworded, and the conditional PRM-27, whose Microcks 1.16 fallback is confirmed in place.
* `docs/devoxx/spike-evidence.md` (French) lists each item with pass or fail, measured values (startup seconds, memory, flush delay, size deviation, journey timing) and the fallback applied; it contains no business data; it is attached to the committee notes only after AXA France's validation of the external submission (CFP section 6 checklist), and internally until then.
* A version table names and pins the Microcks image digest, the OpenTelemetry Collector distribution that ships the `file` exporter and its digest, the secrets-scanner image used by P03-T02 and its digest, the exact Spectral version for the Docker image, and the OpenTelemetry Java agent version and checksum; P02-T04 turns it into `greenapi/resources/versions.lock.json`.
* A list of wording deltas maps each spike-gated promise ID to keep, reword or drop, handed to DGF-001 P02-T02 before 10 January 2027.

Details:
* The committee notes announce "Preuves du spike de faisabilité, sans aucune donnée métier : ⚠️ à joindre après le spike"; publishing the link depends on P03.

References:
* [docs/cfp/devoxx-france-2027.md](../../../docs/cfp/devoxx-france-2027.md): committee notes and the section 6 checklist.

Dependencies:
* P01-T01

<!-- rpi:phase id=P02 -->
### [ ] P02: Lay the foundations: package, single entry point, configuration, contracts

Goals:
* An importable `greenapi` package with one entry point, plugin registries, a layered configuration and binding contracts, plus a test harness and a compatibility baseline, so every later phase plugs into the same backbone.

Dependencies:
* None to start; P01-T02 for the version lock values.

Changes in the map: the new `greenapi/` folder and the `greenapi` CLI and configuration.

<!-- rpi:task id=P02-T01 -->
#### [ ] P02-T01: Create the package, launchers and test harness

Goals:
* `greenapi` runs from a clone on Windows, macOS and Linux, installed or not, and unit tests run offline.

Requirements:
* FR-001, NFR-001, NFR-009, NFR-012; D7 (proposed).
* A top-level `greenapi/` package; `pyproject.toml` declares the console script `greenapi = greenapi.cli:main`, `requires-python >= 3.10` and PyYAML as the only runtime dependency; pytest sits in a dev-only extra; [scripts/requirements.txt](../../../scripts/requirements.txt) is unchanged.
* Root launchers `greenapi.sh` (POSIX) and `greenapi.cmd` (Windows) run `python -m greenapi` from a clone without installation; the root name `greenapi` belongs to the package folder, so no launcher uses it.
* `pyproject.toml` declares `greenapi/resources/` as package data, and the build copies the season-1 files the endpoints stage and the ADR checker need into `greenapi/_season1/`, mirroring the repository layout (`scripts/`, `dashboard/index.save.html`, `.spectral.yml`, `green-score-threshold.json`) so the analyzer's root-relative paths resolve; a locator prefers the clone's own files and falls back to the packaged copy.
* Tests: the packaged copy is byte-identical to the clone's files; an installed wheel runs `greenapi version` and `greenapi config validate` outside the clone.
* Tests live under `tests/greenapi/`, fixtures under `tests/fixtures/` (OpenAPI, HAR, Arazzo, OTLP JSON with stable and legacy attribute names, an orphan root span); upstream services are faked in-process with `http.server`; no network access.
* Run outputs (`reports/greenapi/`, `spikes/` outputs) are git-ignored.

Details:
* There is no test suite today (research C14) and runtime code is stdlib plus PyYAML (research C5).
* Follow the module style of [scripts/architecture_rules.py](../../../scripts/architecture_rules.py) (`from __future__ import annotations`) and the Windows UTF-8 console handling of [scripts/green-api-auto-discover.py](../../../scripts/green-api-auto-discover.py).
* Illustrative layout: `cli.py`, `config/`, `plugins.py`, `stages/`, `observers/`, `arazzo/`, `analysis/`, `simulation/`, `gate/`, `report/`, `dashboard/`, `resources/`.

References:
* [.gitignore](../../../.gitignore): `reports/` is already ignored.
* [.copilot-tracking/research/2026-12-06/devoxx-green-api-flows-research.md](../../research/2026-12-06/devoxx-green-api-flows-research.md):
  * C5 and C14 under `### Evidence Log`.

Dependencies:
* None

<!-- rpi:task id=P02-T02 -->
#### [ ] P02-T02: Define the command line, the stage pipeline and the plugin API

Goals:
* The command tree, the exit codes and the plugin registries exist, so built-in and third-party stages, traffic sources, observers, signal detectors and renderers plug in the same way, and `greenapi run` chains the registered stages in a fixed order.

Requirements:
* FR-001, FR-003, FR-033, NFR-002, NFR-017; D1; PRM-16, PRM-34.
* Contract (binding command names, options, stage order and exit codes):

  ```text
  greenapi [--config FILE] [--profile NAME] [--set KEY=VALUE]... [--run-dir DIR]
           [--lang fr|en] [--json] [--verbose] [--non-interactive] <command>

  run (default)   endpoints > record > mock > model > replay > analyze > simulate > gate, then report
                  [--only S,..] [--skip S,..] [--from S] [--to S] [--resume RUN_DIR] [--baseline FILE]
  endpoints | record | mock | model | replay | analyze | simulate | gate      one stage
  init | doctor [--lab] | prefetch [--export FILE | --import FILE]
  demo [--cut conf|tia|lab] [--from S] [--fallback]
  report [RUN_DIR] | compare RUN_A RUN_B | serve [--port N] | lab check STEP
  config show | config validate | plugins list | version

  Exit codes: 0 success; 1 endpoint score below endpoints.min_score; 2 ADR violation;
  3 journey budget or regression violation; 4 incomplete observation in strict mode;
  5 invalid input; 6 environment failure; 130 interrupted after teardown.
  Gate outcomes 1 to 4 can combine: the process returns the highest one and the summary lists all.
  ```

* Plugin API (binding names): `PLUGIN_API = 1`; protocols `Stage`, `TrafficSource`, `Observer`, `SignalDetector`, `Renderer`; a `Registry` with `register` and lookup by kind and name; plugins load from the `plugins:` configuration key and from the entry-point group `greenapi.plugins`, each exposing `PLUGIN_API` and `register(registry)`; another major version is refused with a clear message.
* Each stage declares the artefacts it needs and returns `ok`, `skipped`, `partial` or `failed` with a message and the next suggested command.
* `--json` writes machine-readable results to stdout and logs to stderr; `--lang` selects the language of the dashboard and the Markdown summary, while command-line messages stay in English.
* `plugins list` prints every registered plugin with its kind, name, origin (built-in, configuration or entry point) and plugin API version.
* Unit tests: parsing, exit-code combination, a test plugin outside the package that registers a signal detector and a stage, refusal of a wrong API version.

Details:
* The `CHECKERS` registry of [scripts/adr_rules.py](../../../scripts/adr_rules.py) is the in-repo precedent (research C9).
* `importlib.metadata.entry_points(group=...)` is stdlib from Python 3.10.
* Command-line messages are in English; the dashboard carries French and English (P09). Resume, locks, timeouts and teardown are added in P10-T01.

References:
* [scripts/adr_rules.py](../../../scripts/adr_rules.py): `CHECKERS`, `evaluate_adrs`.
* [scripts/start.sh](../../../scripts/start.sh): flags users already know (`--target`, `--swagger`, `--bearer`).

Dependencies:
* P02-T01

<!-- rpi:task id=P02-T03 -->
#### [ ] P02-T03: Build the layered configuration

Goals:
* One `greenapi.yaml`, validated by a published JSON Schema and layered from opinionated defaults to flags, tells the user where each effective value comes from.

Requirements:
* FR-002, FR-003, NFR-016; PRM-25; D1, D7.
* Contract (binding top-level keys; nested values illustrative):

  ```yaml
  version: 1
  profile: local            # local | demo | ci | lab
  project: {name: quote-journey}
  target: {url: "http://127.0.0.1:8081", openapi: null, java_agent: true, auth: {bearer_env: null},
           start: {command: null, env: {}, health: /actuator/health, timeout_s: 90}}
  dependencies: [{name: pricing, contract: contracts/pricing.openapi.yaml, mode: mock, url: null, env: PRICING_API_URL}]
  journeys: [{id: getQuote, arazzo: null, inputs: journeys/getQuote.inputs.yaml, repeat: 3}]
  record: {source: auto, command: null, har: null, timeout_s: 120}
  stages: {endpoints: true, record: true, mock: true, model: true, replay: true, analyze: true, simulate: true, gate: true}
  endpoints: {min_score: null, repeat: 3}
  services: {runtime: auto, microcks: {mode: auto, url: null, allow_import_on_named: false}, collector: {mode: auto}, ports: {}}
  analysis: {min_confidence: high, signals: {}}
  methodology: {network_kwh_per_gb: {}, server_power_w: {}, carbon_intensity_g_per_kwh: {}, mock_wh_per_call: 0}
  budgets: {getQuote: {max_calls: 10, max_wire_kb: 100, max_latency_ms: 1500, forbid: [n_plus_one],
            regression: {calls_pct: 0, wire_bytes_pct: 5}}}
  simulation: {variant_version: "{version}-optimised", apply: [batch, fields, dedupe, compression, conditional_get]}
  report: {dir: reports/greenapi, lang: fr, open: false, keep_runs: 20}
  safety: {allow_hosts: [127.0.0.1, localhost], allow_writes: false, capture_bodies: false,
           keep_recordings: false, bind: 127.0.0.1, secret_headers: [], secret_fields: []}
  ci: {strict: true, baseline: null, allow_no_baseline: false}
  plugins: []
  ```

* Precedence: built-in defaults, then profile defaults, then the file, then environment variables `GREENAPI_<SECTION>__<KEY>`, then `--set` and flags; `greenapi config show` prints each value with its origin; `greenapi config validate` exits 5 on error.
* Unknown keys are rejected with a "did you mean" suggestion; relative paths resolve from the file's folder; secrets are named through `*_env` keys and never stored; the manifest snapshot redacts them.
* The schema is published as `greenapi/resources/greenapi.schema.json` for editor completion; a stdlib validator covers the subset the schema uses (types, enums, required, `additionalProperties`, patterns).
* Unit tests: precedence, origins, suggestion, redaction, profiles, path resolution; a schema contract test validates the full example above and every profile's defaults, and rejects an unknown key.

Details:
* [green-score-threshold.json](../../../green-score-threshold.json) stays the season-1 threshold file (NFR-003); the endpoints stage reads `minScore` from it.
* No `jsonschema` dependency (research C5).

References:
* [green-score-threshold.json](../../../green-score-threshold.json): season-1 threshold and architecture keys.

Dependencies:
* P02-T02

<!-- rpi:task id=P02-T04 -->
#### [ ] P02-T04: Define the run folder, manifest and report contracts

Goals:
* Every stage and renderer reads and writes the same versioned artefacts in one run folder, so a run can be resumed, compared, rendered again or uploaded as a CI artefact.

Requirements:
* FR-012 to FR-016 (shape), FR-019, NFR-004, NFR-006, NFR-014; PRM-11, PRM-17, PRM-20; D2, D9.
* Run folder contract (binding):

  ```text
  reports/greenapi/index.json        run history
  reports/greenapi/latest.json       pointer to the latest run
  reports/greenapi/runs/<YYYYMMDD-HHMMSS>-<profile>/
    run.json  journeys-report.json  summary.md  dashboard.html
    endpoints/  arazzo/  plans/  contracts/  logs/
    recordings/  traces/             raw data: deleted when the run succeeds; kept after a failure or an
                                     interruption for --resume, then deleted when the next run starts without
                                     resuming it or on `greenapi clean`; kept always with safety.keep_recordings
  ```

* `run.json`: tool version, redacted configuration snapshot, image digests and agent version, stages with status, start, end, duration and message, observer status, `fallback` flag, exit code.
* `journeys-report.json` contract (binding field names and nesting; values illustrative):

  ```json
  {
    "schema": "greenapi.journeys/v1",
    "tool": {"name": "greenapi", "version": "1.0.0"},
    "run": {"id": "20270301-100000-demo", "profile": "demo", "timestamp": "2027-03-01T10:00:00Z",
            "fallback": false, "partial": false,
            "observers": {"runner": "ok", "recorder": "ok", "traces": "ok | skipped | failed",
                          "microcks": "ok | skipped | shared"}},
    "methodology": {"functional_unit": "completed journey",
      "network_kwh_per_gb": {"value": 0, "low": 0, "high": 0, "unit": "kWh per decimal GB", "source": "..."},
      "server_power_w": {"value": 0, "low": 0, "high": 0, "source": "..."},
      "carbon_intensity_g_per_kwh": {"value": 0, "low": 0, "high": 0, "source": "...", "year": 0},
      "mock_wh_per_call": 0,
      "embodied": "excluded; deviation from ISO/IEC 21031, which requires embodied emissions"},
    "endpoints": {"status": "ok | skipped | failed", "score": {"total": 0, "max": 123}, "min_score": 0,
                  "report": "endpoints/latest-report.json", "dashboard": "endpoints/index.html"},
    "journeys": [{
      "id": "getQuote", "origin": "arazzo | generated", "status": "completed | failed", "runs": 3,
      "metrics": {"external_calls": 0, "internal_calls": 0, "db_calls": 0, "fan_out": 0.0,
                  "wire_bytes": 0, "decoded_bytes": 0, "latency_ms": 0, "exclusive_ms": 0},
      "footprint": {"energy_wh": {"value": 0, "low": 0, "high": 0},
                    "carbon_g": {"value": 0, "low": 0, "high": 0}},
      "steps": [{"stepId": "s1", "operation": "POST /devis", "status": 201, "attempts": 1,
                 "trace_id": "...", "span_id": "...", "wire_bytes": 0, "latency_ms": 0,
                 "internal_calls": [{"service": "pricing", "operation": "GET /tarifs/{id}", "kind": "http | db",
                                     "correlation": "traceparent | header | time-window",
                                     "wire_bytes": 0, "decoded_bytes": 0, "latency_ms": 0,
                                     "fields_total": 0, "fields_used": ["/id"]}]}],
      "signals": [{"id": "n_plus_one-1", "kind": "n_plus_one", "confidence": "high | medium | low",
                   "assessable": true,
                   "anchors": [{"rule": "US05", "title": "Choose the correct API based on use case",
                                "relation": "covered | related | listed",
                                "source": "API-Green-Score/APIGreenScore (CC BY-NC-ND)"}],
                   "extension": true, "evidence": {}, "savings": {"calls": 0, "bytes": 0, "ms": 0},
                   "recommendation": {"action": "...", "parameters": {}, "priority": "high | medium | low",
                                      "adr_template": "templates/adr/0005-fields-filtering-de08.md"}}],
      "simulation": {"variant": "pricing:1.0-optimised", "level": "dependency calls on Microcks",
                     "baseline_plan": "plans/getQuote.baseline-plan.arazzo.yaml",
                     "optimised_plan": "plans/getQuote.optimised-plan.arazzo.yaml",
                     "before": {"calls": 0, "wire_bytes": 0, "latency_ms": 0},
                     "after": {"calls": 0, "wire_bytes": 0, "latency_ms": 0},
                     "delta": {"calls": 0, "wire_bytes": 0, "latency_ms": 0,
                               "energy_wh": {"value": 0, "low": 0, "high": 0}},
                     "not_modelled": ["orchestrator CPU", "real database", "network topology"],
                     "projected_budget": {"status": "would_pass | would_fail", "rules": []}},
      "budget": {"status": "passed | failed | not_configured", "rules": [], "baseline": null, "regressions": []}
    }],
    "microcks": {"version": "1.16.0", "instance": "run-scoped | user-given", "imported": [],
                 "invocations_delta": {}, "cross_check": "match | mismatch | unreliable | skipped"},
    "adr": {"status": "ok | skipped | failed", "results": []},
    "verdict": {"status": "passed | failed", "exit_code": 0, "reasons": []}
  }
  ```

* `simulation` is `null` for a journey the simulate stage did not process; `endpoints`, `microcks` and `adr` keep their key with status `skipped` when their stage did not run.
* JSON Schemas for `run.json` and `journeys-report.json` live under `greenapi/resources/`; contract tests validate fixtures against them; `greenapi/resources/versions.lock.json` holds the P01-T02 pins.

Details:
* Adapted from the DGF-001 P01-T02 contract: renamed schema, per-journey simulation, an `endpoints` summary (D2), no composite score (D9), a `verdict` block and a `fallback` flag (PRM-20).
* The season-1 `bytes_to_wh` divides by 1024³ (GiB) while published coefficients are per decimal GB (research C2, W4); the journey footprint uses decimal GB and the documentation states the difference.
* Carbon intensity has no silent default: its default value cites a source and a year (research W5), and that source's licence must allow redistribution in the public repository, which this task checks and records; IEA-derived factors need a paid agreement (research W5), so if no redistributable source is confirmed, the key has no default and the demo configuration sets a cited value; the season-1 Markdown uses an unsourced 53 gCO2e/kWh (research C4).

References:
* [scripts/generate-dashboard.py](../../../scripts/generate-dashboard.py): `generate_markdown` and its hard-coded factor.
* [.copilot-tracking/plans/2026-12-06/devoxx-green-api-flows-plan.md](../2026-12-06/devoxx-green-api-flows-plan.md):
  * P01-T02 contract.

Dependencies:
* P02-T01, P02-T02, P02-T03; P01-T02 for the lock values

<!-- rpi:task id=P02-T05 -->
#### [ ] P02-T05: Capture the compatibility baseline of the season-1 tools

Goals:
* Golden outputs of the season-1 tools exist and fail a test when a change to a shared file alters them.

Requirements:
* NFR-003, NFR-009; supersedes DGF-001 P01-T04.
* Golden outputs: the analyzer report from a spec-only or in-process fake run with `--skip-spectral` and `--skip-dashboard`, the season-1 dashboard rendered from it, ADR evaluation results on a fixture copy of the ten season-1 templates (`tests/fixtures/adr-season1/`, because P07-T01 and P08-T02 add templates to [templates/adr](../../../templates/adr), all of which carry `status: accepted`), and [scripts/check-promises-coverage.py](../../../scripts/check-promises-coverage.py) output in default and `--strict` modes.
* Timestamps and durations are normalised before comparison; a golden changes only through a named refresh command (for example `pytest --update-goldens`) with a review note in the changes record.

Details:
* Shared files this plan changes: [scripts/adr_rules.py](../../../scripts/adr_rules.py) (P08-T02), [README.md](../../../README.md) and docs (P12-T02), [Dockerfile](../../../Dockerfile) (P12-T04), [.gitignore](../../../.gitignore); the analyzer and [scripts/generate-dashboard.py](../../../scripts/generate-dashboard.py) are called, not changed.
* [scripts/green-api-auto-discover.py](../../../scripts/green-api-auto-discover.py) offers `--dry-run` and spec-only runs for offline fixtures.

References:
* [scripts/green-api-auto-discover.py](../../../scripts/green-api-auto-discover.py): `main` and its report output.

Dependencies:
* P02-T01

<!-- rpi:phase id=P03 -->
### [ ] P03: Publish the public repository

Goals:
* A public GitHub repository receives the tool, the demo, the Lab and the docs through a repeatable export that cannot leak internal content, so attendees get "un dépôt prêt à cloner" and can reuse the pipeline on their own APIs.

Dependencies:
* D5 inputs (organisation, repository name, licence) and AXA France approval; P02-T01 for the first export.

Changes in the map: the public export, part of CI templates, docs, Lab kit, promise register and public export.

<!-- rpi:task id=P03-T01 -->
#### [ ] P03-T01: Prepare the public repository

Goals:
* The public repository exists with its licence, README, contribution and security files, and a CI that runs the tool's tests on three operating systems.

Requirements:
* FR-031; PRM-18; D5.
* Organisation, name and licence come from AXA France's answer, recorded in the changes record before creation.
* Third-party notices cover Microcks and OpenTelemetry (Apache-2.0) and Spectral, and the APIGreenScore attribution (CC BY-NC-ND: titles quoted unchanged, no rule text redistributed).
* Public CI (GitHub Actions) runs unit and contract tests on Linux, Windows and macOS; the end-to-end job (P12-T01) runs on Linux with containers.
* Branch protection on the default branch; secret scanning and push protection enabled.

Details:
* `.github/` is git-ignored internally (research C17), so public workflow files are kept in an export-only folder such as `publish/github/` and placed by the export.
* The APIGreenScore licence reading is still to confirm (CFP checklist); until then, reports, docs and exported code quote official titles only and copy no official rule text, and the first public push waits for the confirmed reading (P03-T02).

References:
* [.gitignore](../../../.gitignore): `.github/`, `reports/` and `.checkouts/` are ignored.
* [.copilot-tracking/research/2026-12-06/devoxx-green-api-flows-research.md](../../research/2026-12-06/devoxx-green-api-flows-research.md):
  * C17 and W13 under `### Evidence Log`.

Dependencies:
* D5 inputs

<!-- rpi:task id=P03-T02 -->
#### [ ] P03-T02: Build the export with allow-list, deny-list and secrets scan

Goals:
* One command produces the public tree from an explicit allow-list, refuses to publish when internal content is found, and pushes it without internal history.

Requirements:
* FR-031, NFR-006; D5.
* An allow-list manifest (for example `publish/manifest.yaml`) names the exported paths: `greenapi/`, `pyproject.toml`, the launchers, `samples/journey-demo/`, `lab/`, `templates/ci/greenapi-*.yml`, [templates/adr](../../../templates/adr), the season-1 files the endpoints stage needs ([scripts/green-api-auto-discover.py](../../../scripts/green-api-auto-discover.py), [scripts/architecture_rules.py](../../../scripts/architecture_rules.py), [scripts/adr_rules.py](../../../scripts/adr_rules.py), [scripts/generate-dashboard.py](../../../scripts/generate-dashboard.py), [dashboard/index.save.html](../../../dashboard/index.save.html), [.spectral.yml](../../../.spectral.yml), [green-score-threshold.json](../../../green-score-threshold.json)), and the tool's documentation folders `docs/greenapi/` and `docs/international/greenapi/` (P12-T02); export-only files under `publish/github/workflows/` are placed into `.github/workflows/` of the public tree.
* A versioned deny-list fails the export on any match: `reports/`, `.checkouts/`, `.azure_pipeline/`, `.copilot-tracking/`, `docs/cfp/`, [docs/PROMISES-COVERAGE.md](../../../docs/PROMISES-COVERAGE.md) and its copies, [Axa Summit Workshop CFP.md](../../../Axa%20Summit%20Workshop%20CFP.md), the season-1 workshop pages, [scripts/sobriit_sender.py](../../../scripts/sobriit_sender.py), internal host names and organisations (for example `dev.azure.com/axafrance`, `axa-iardp`), AXA-only options.
* A pinned secrets scanner (the image named in P01-T02) scans the exported tree; any finding blocks the push.
* The export builds a fresh tree, commits once per release with no internal history, and has a dry-run that lists the files; the push needs `--confirm` and an approval of the dry-run list recorded in the changes record; it also pushes the CI demo branches (P11-T04) and the `lab/step-N` branches (P13-T03).
* Licence gate: the first public push and every release tag wait for the confirmed reading of the APIGreenScore licence (P03-T01).
* Tests: a deny-listed path or string fails the export, a missing allow-listed path fails it, a planted fake secret blocks it, the dry-run lists exactly the allow-listed files, and a push without `--confirm` is refused.

Details:
* Files tracked under `reports/` describe internal APIs (`git ls-files reports`), which is why the export uses an allow-list instead of cleaning this history.
* [scripts/start.sh](../../../scripts/start.sh) carries AXA-only options (`--app-code`, `--app-dsi`, `--app-tribe`, `--send-to-sobriit`) and is not exported: `greenapi` calls the analyzer directly (D2).
* Exported season-1 files are reviewed once for AXA-specific content; the deny-list catches regressions afterwards.

References:
* [scripts/start.sh](../../../scripts/start.sh): AXA-only options.
* [scripts/sobriit_sender.py](../../../scripts/sobriit_sender.py): internal integration, never exported.

Dependencies:
* P03-T01, P02-T01

<!-- rpi:phase id=P04 -->
### [ ] P04: Observe without touching code

Goals:
* Capture the structure, timing and payload shape of every external and internal call of a journey, with services started and stopped by the tool, while observed services change only base URLs and a JVM flag.

Dependencies:
* P02; P01-T02 for pins and fallbacks.

Changes in the map: the observers (services, recorder, Microcks adapter, trace import, target wiring, traffic sources).

<!-- rpi:task id=P04-T01 -->
#### [ ] P04-T01: Run services in run-scoped containers

Goals:
* The tool starts, waits for, logs and stops Microcks and the Collector on Docker or Podman, with pinned images and loopback ports, and leaves no container behind.

Requirements:
* FR-004, NFR-008, NFR-012, NFR-014, NFR-015; PRM-04, PRM-31.
* Runtime order: configuration, then Podman, then Docker, as [scripts/_container-runtime.sh](../../../scripts/_container-runtime.sh) does; no runtime gives exit 6 with the fix, unless the stages that need containers are skipped.
* Containers carry a `greenapi.run=<id>` label; teardown in reverse order on success, failure and Ctrl+C; orphans of a crashed run are removed at the next start.
* A declared port map; a port in use gives exit 6 with the port and, when available, the process; ports published on 127.0.0.1 by default (NFR-008).
* Each service container gets a memory limit from the configuration (defaults set from the P11-T02 measurements, NFR-011).
* An artefact cache in the user's cache folder pulls each pinned image by digest and downloads the OpenTelemetry Java agent with its checksum on first use; P04-T05 and P10-T03 reuse it.
* Readiness waits with timeouts; container logs go to `logs/`.
* Volume mounts work with Windows paths from Python, without Git Bash.
* Unit tests with a fake runtime command; an integration test when a runtime exists.

Details:
* Microcks Uber native starts in about 2.6 s (research W19); the Collector needs a writable mounted folder (research W27).
* The `MSYS_NO_PATHCONV` guard of [scripts/creedengo-analyzer.sh](../../../scripts/creedengo-analyzer.sh) concerns Bash only; `greenapi` passes arguments as lists to `subprocess`.

References:
* [scripts/_container-runtime.sh](../../../scripts/_container-runtime.sh): detection behaviour to mirror.

Dependencies:
* P02-T02, P02-T04

<!-- rpi:task id=P04-T02 -->
#### [ ] P04-T02: Implement the recording proxy

Goals:
* A stdlib proxy with an ingress route and one egress route per dependency forwards calls and writes HAR 1.2 entries with wire and decoded sizes, timings, status, masked headers, correlation fields, field paths and keyed hashes.

Requirements:
* FR-005, NFR-006, NFR-008; PRM-03.
* Ingress: client, then recorder, then target; egress: target, then recorder, then Microcks or the real dependency.
* Custom HAR fields use the `_` prefix, for example `_greenapi: {route, direction, journey, step, traceparent, wire_bytes, decoded_bytes, gzip_estimate_bytes, fields: [{path, hash}]}`.
* `Authorization`, `Cookie`, `Set-Cookie` and the headers and fields listed in `safety.secret_headers` and `safety.secret_fields` are masked; other header values follow NFR-006 (short clear list, hashed otherwise); body, query and path-parameter values are stored as field paths or URL templates plus keyed hashes (HMAC with a per-run key kept in memory) unless `safety.capture_bodies` is true.
* An egress route to a dependency in `real` mode applies NFR-007: its host must be in `safety.allow_hosts`, and non-idempotent methods are refused unless `safety.allow_writes` is true; a test refuses a POST to a non-listed host during record.
* Wire bytes are measured as received; gzip and deflate are decoded with `zlib`; Brotli keeps wire bytes only and marks the decoded size unknown; identity responses get a local gzip estimate (level 6) for the uncompressed-exchange signal.
* An unreachable upstream gets `502` with a clear message and the failure is recorded; bodies are never modified.
* Entries are written only inside a recording session opened by the record, replay and simulate stages; outside a session the proxy forwards without writing, so the endpoints stage never pollutes journey recordings.
* Binds 127.0.0.1 by default; another address needs `safety.bind` and prints a warning.
* Unit tests: forwarding, sizes for gzip and identity, gzip estimate, masking and hashing, correlation headers, the `502` path.

Details:
* Microcks neither records traffic nor counts proxied calls (research W21, W22), so the proxy is the only zero-code payload source.
* Correlation headers: `traceparent`, `x-greenapi-journey`, `x-greenapi-step`.
* The analysis infers "fields used" from field paths and hashes (P06-T02); the recorder only stores them.

References:
* [scripts/green-api-auto-discover.py](../../../scripts/green-api-auto-discover.py): `measure_endpoint` measures identity bodies only (research C3).
* [.copilot-tracking/research/2026-12-06/devoxx-green-api-flows-research.md](../../research/2026-12-06/devoxx-green-api-flows-research.md):
  * C3, W21, W22.

Dependencies:
* P02-T04

<!-- rpi:task id=P04-T03 -->
#### [ ] P04-T03: Implement the Microcks adapter and recorded mocks

Goals:
* Contracts and recorded examples load into a run-scoped or explicitly named Microcks without overwriting anything, mock URLs resolve per dependency, invocation deltas are read and imports are cleaned up.

Requirements:
* FR-008, NFR-006, NFR-014; PRM-05, PRM-30.
* Image `quay.io/microcks/microcks-uber:1.16.0-native` pinned by digest (P01-T02); `services.microcks.mode` is `auto` (run-scoped instance), `url` (named instance) or `off` (Microcks stages skipped with a warning).
* On a named instance: imports need `services.microcks.allow_import_on_named: true`; an existing service name and version is reused only when its content hash matches the import, otherwise the import is refused with exit 5; every import is listed in the report and removed at the end, and a removal failure marks the run partial with the residue listed; the cross-check is marked `unreliable`.
* OpenAPI imports as main artefact; HAR or APIExamples as secondary; contracts are bundled into one file before upload.
* Recorded mocks: the HAR is split per dependency with `microcksId: <name>:<version>` and `apiPrefix` when needed, only for recordings made with body capture on synthetic or non-production traffic.
* Invocation counts are a delta per recording session: a snapshot at the start and at the end of each session (record, replay, simulate), read after the flush delay measured in P01-T01, so the endpoints stage's calls stay outside the cross-check.
* The `mock` stage is idempotent: it adds recorded examples when allowed and checks that every dependency in `mock` mode answers from Microcks before replay.
* Egress routes are bound when the recorder starts: a dependency in `mock` mode routes to its Microcks mock, its contract being imported at that moment, and a dependency in `real` mode routes to its URL under NFR-007; so the record stage already reaches mocks, whether it runs alone or inside `greenapi run`.
* Unit tests with an in-process fake of the Microcks API: import, URL resolution, no overwrite, delta and wait, HAR split.

Details:
* Upload with `POST /api/artifact/upload?mainArtifact=true|false`; mocks under `/rest/{service}/{version}/...` (research W20); counts under the `/api/metrics/invocations/` prefix per service and version (research W21), the exact query shape being confirmed in P01-T01; direct upload does not resolve external `$ref`.
* When the tool runs inside a container it cannot start sibling containers: use `services.microcks.url`; mounting the Docker socket is discouraged.

References:
* [.copilot-tracking/research/2026-12-06/devoxx-green-api-flows-research.md](../../research/2026-12-06/devoxx-green-api-flows-research.md):
  * W19 to W23.

Dependencies:
* P04-T01

<!-- rpi:task id=P04-T04 -->
#### [ ] P04-T04: Import OpenTelemetry traces

Goals:
* OTLP JSON Lines files written by the Collector become span trees with HTTP client, server and database spans, durations, captured headers and parent links.

Requirements:
* FR-007, NFR-006; PRM-04, PRM-09.
* Stable and legacy HTTP attribute names are accepted (`http.request.method` and `http.method`, `http.response.status_code` and `http.status_code`), confirmed against the spike output; database attribute names (candidates `db.query.text` and `db.statement`) and the agent's JDBC span capture are not covered by the research, so P01-T01 records them from the spike output, and PRM-09 stays spike-gated.
* Captured headers (`content-length`, `content-encoding`, `etag`) are read when present; missing sizes are reported unknown, never guessed.
* A root span whose parent id is absent from the files attaches to the runner step whose span id matches.
* SQL text is kept only as a normalised query identity with literals removed.
* Resources ship a Collector configuration (OTLP receiver on 127.0.0.1, `file` exporter with rotation) and the agent environment (`JAVA_TOOL_OPTIONS=-javaagent:...`, `OTEL_EXPORTER_OTLP_ENDPOINT`, header-capture variables, metrics and logs exporters off).
* Without a runtime or without files, `traces` is `skipped` and analysis continues on recorder data; user-supplied OTLP files are accepted.
* Unit tests on the P02-T01 fixtures.

Details:
* File format: JSON Lines of `TracesData`, unordered (research W26); written by the Collector `file` exporter (research W27); header capture through `OTEL_INSTRUMENTATION_HTTP_*_CAPTURE_*_HEADERS` (research W29).
* Traces give structure and timing; payload fields for over-fetching come from the recorder.

References:
* [.copilot-tracking/research/2026-12-06/devoxx-green-api-flows-research.md](../../research/2026-12-06/devoxx-green-api-flows-research.md):
  * W26 to W29.

Dependencies:
* P04-T01

<!-- rpi:task id=P04-T05 -->
#### [ ] P04-T05: Wire the target without code change

Goals:
* The tool starts the target with its dependency base URLs pointing to egress routes and the Java agent attached, or prints the exact environment lines when the user starts it, then waits for its health endpoint.

Requirements:
* FR-024 (wiring), NFR-001; PRM-02.
* With `target.start.command`, the process receives each `dependencies[].env` set to its egress route, `JAVA_TOOL_OPTIONS` with `-javaagent` when `target.java_agent` is true, and the OpenTelemetry exporter variables; health wait with timeout; output to `logs/target.log`; stopped at teardown.
* The wiring is a function any stage can call: a stage run on its own starts the target itself, and inside `greenapi run` P10-T01 starts it once and later stages reuse it; tests use a fake target.
* Without `target.start`, the stage prints the environment lines in PowerShell and POSIX syntax, then waits for the health URL.
* The agent jar comes from the P04-T01 artefact cache and is checked against its pinned checksum.
* Unit tests with a fake target process.

Details:
* Diagram 3 promises "Des URL de base redirigées et un flag JVM"; diagram 2 promises "des URL de base et un agent OpenTelemetry suffisent".

References:
* [docs/cfp/diagrams/03-architecture.svg](../../../docs/cfp/diagrams/03-architecture.svg): promised wiring.

Dependencies:
* P04-T01, P04-T02, P04-T04

<!-- rpi:task id=P04-T06 -->
#### [ ] P04-T06: Implement the record stage and its traffic sources

Goals:
* A journey played once, by a command, by hand, from a browser HAR or from an existing Arazzo, ends as a recording of its external and internal calls.

Requirements:
* FR-006, FR-033; PRM-03.
* Traffic sources are `TrafficSource` plugins: `command` (runs the configured command with `GREENAPI_BASE_URL` set to the ingress route), `manual` (keeps the routes open until Enter or a timeout and prints the ingress URL), `har` (imports a HAR as external calls; internal calls need a live run), `arazzo` (replays an existing workflow through the ingress route).
* `record.source: auto` picks `arazzo` when the journey has one, else `command` when configured, else `manual`; in a non-interactive run, `manual` exits 5 with the fix (set `record.source`).
* Each recording names its journey; a recording with no internal call warns that the target may not use the egress routes.
* Unit tests for each source with fakes.

Details:
* Existing end-to-end tests or a Newman run can be the `command` source; the demo ships a journey driver (P11-T02).
* The season-1 scenario file (research C15) can feed journey inputs.

References:
* [scripts/green-api-auto-discover.py](../../../scripts/green-api-auto-discover.py): scenario mechanism (research C15).

Dependencies:
* P04-T02, P04-T05, P05-T03

<!-- rpi:phase id=P05 -->
### [ ] P05: Model and replay journeys with Arazzo

Goals:
* Load or generate Arazzo descriptions of business journeys and replay them deterministically with step-level trace context, so journeys become the functional unit without anyone writing Arazzo by hand.

Dependencies:
* P02; P04-T02 for the recording format and routes.

Changes in the map: the Arazzo engine.

<!-- rpi:task id=P05-T01 -->
#### [ ] P05-T01: Load, validate and evaluate Arazzo documents

Goals:
* Arazzo 1.0.x documents and the 1.1.0 additions `dependsOn` and `timeout` load into a model whose operations resolve against their OpenAPI sources and whose runtime expressions evaluate.

Requirements:
* FR-009, NFR-002.
* Supported expressions: `$inputs`, `$steps.<id>.outputs`, `$response.body#/<pointer>`, `$response.header.<name>`, `$statusCode`, `$url`, `$method`; an unsupported construct fails with exit 5 and names the construct.
* A remote `sourceDescriptions` URL is fetched only from a host in `safety.allow_hosts` (NFR-007).
* A reference page lists the supported 1.0.x constructs, the 1.1.0 additions and the refused constructs (published in P12-T02).
* Unit tests: loading, operation resolution, every expression form; construct names checked against the specification text.

Details:
* Spec constructs and expression examples: research W7; Redocly Respect targets 1.0.1 (research W8), the later fallback named by DGF-001 D4.

References:
* [.copilot-tracking/research/2026-12-06/devoxx-green-api-flows-research.md](../../research/2026-12-06/devoxx-green-api-flows-research.md):
  * W7, W8.

Dependencies:
* P02-T01

<!-- rpi:task id=P05-T02 -->
#### [ ] P05-T02: Generate Arazzo workflows from recordings

Goals:
* The recorded external calls of a journey become an Arazzo 1.0.1 workflow whose data dependencies are runtime expressions, with observed repetitions kept as evidence.

Requirements:
* FR-010, NFR-002, NFR-006; PRM-06.
* The output is deterministic for the same input.
* Value matching ignores short or common values (threshold configurable), labels each inferred link with a confidence, and compares keyed hashes when bodies are not captured, so the emitted Arazzo contains only JSON pointers and parameter names.
* Collapsed repetitions (for example polling) keep their count and varying parameters in an `x-greenapi-` extension.
* The `model` stage uses the provided Arazzo when `journeys[].arazzo` exists and generates one otherwise; both land in `arazzo/`.
* Unit tests with golden HAR fixtures: inference, confidence labels, determinism.

Details:
* No open-source tool generating Arazzo from traffic was found in scoped searches (research W11); the CFP track re-checks this claim before submission.
* Emit 1.0.1 for Spectral and Respect compatibility (research W8, W10).

References:
* [.copilot-tracking/research/2026-12-06/devoxx-green-api-flows-research.md](../../research/2026-12-06/devoxx-green-api-flows-research.md):
  * W10, W11.

Dependencies:
* P04-T02, P05-T01

<!-- rpi:task id=P05-T03 -->
#### [ ] P05-T03: Implement the built-in Arazzo runner

Goals:
* Workflows execute through the ingress route with one trace context per step, honouring inputs, order, criteria, retries and outputs, and record every attempt with its timing.

Requirements:
* FR-011, NFR-002, NFR-007; PRM-07, PRM-24.
* Supports `onSuccess` and `onFailure` actions `end`, `goto` and `retry` with `retryAfter` and `retryLimit`; `dependsOn` ordering; step `timeout`; `journeys[].repeat`.
* Each journey run gets its own trace id and each step its own span id, sent as a W3C `traceparent`; both are stored per step; `x-greenapi-journey` and `x-greenapi-step` are added for the recorder.
* Event-stream wait: a step marked with the documented `x-greenapi-stream` extension reads a `text/event-stream` response until an event matches its criteria or the timeout expires, so the event-based fix of the Lab replaces polling.
* Safe replay (NFR-007): hosts outside `safety.allow_hosts` are refused; non-idempotent steps to hosts other than the run-scoped Microcks need `safety.allow_writes` and are never retried, an explicit `retry` action on such a step being refused with a reported reason; calls to the run-scoped Microcks are always allowed, since the tool created it; `--dry-run` lists the planned calls.
* Unit tests: criteria, retries, `goto`, `dependsOn`, timeouts, stored identifiers, the event-stream wait, a refused POST to a host outside the allow-list.

Details:
* Retries are how polling appears in a journey; every attempt stays in the record.
* Engine choice confirmed by DGF-001 D4 (built-in stdlib runner); the event-stream wait is an analyzer extension, labelled as such in the Arazzo reference page.
* ADR template [templates/adr/0007-events-over-polling-ar01.md](../../../templates/adr/0007-events-over-polling-ar01.md) already verifies an SSE endpoint (`sse_endpoint` checker).

References:
* [scripts/adr_rules.py](../../../scripts/adr_rules.py): `_check_sse_endpoint`.
* [.copilot-tracking/research/2026-12-06/devoxx-green-api-flows-research.md](../../research/2026-12-06/devoxx-green-api-flows-research.md):
  * W7 to W9.

Dependencies:
* P04-T02, P05-T01

<!-- rpi:task id=P05-T04 -->
#### [ ] P05-T04: Lint Arazzo documents when Spectral is available

Goals:
* Provided and generated Arazzo documents are linted with the built-in `spectral:arazzo` ruleset, as non-blocking warnings.

Requirements:
* FR-009, NFR-003.
* The ruleset lives in its own file (for example `.spectral-arazzo.yml` extending `spectral:arazzo`); [.spectral.yml](../../../.spectral.yml) stays unchanged.
* Lint findings never change the exit code; a document Spectral does not recognise (Arazzo 1.1.0 may not be matched, research W10) gives a "not linted" notice; no Spectral installed gives a "skipped" notice; unit tests cover both notices with a stubbed Spectral.

Details:
* Spectral is in the Docker image (research C6); its Arazzo matcher targets 1.0.x (research W10).

References:
* [Dockerfile](../../../Dockerfile): Spectral installation.

Dependencies:
* P05-T01, P05-T02

<!-- rpi:phase id=P06 -->
### [ ] P06: Analyse endpoints and journeys

Goals:
* Turn replays, recordings, traces and the season-1 score into per-journey metrics, flow signals with honest anchors, a transparent footprint, and an "endpoints against journey" view, which is the measurement "beyond the endpoint" the talks promise.

Dependencies:
* P04, P05.

Changes in the map: analysis and gate (assembly, signals, footprint, endpoints stage).

<!-- rpi:task id=P06-T01 -->
#### [ ] P06-T01: Assemble journeys and compute metrics

Goals:
* Each replayed journey has a call tree joining its external steps to the internal HTTP and database calls they caused, with call counts, fan-out, bytes, latency and exclusive time.

Requirements:
* FR-012, NFR-002; PRM-01, PRM-30.
* Correlation order: the runner's `traceparent` first, then the recorder headers, then step time windows; the method is recorded per call.
* A journey is `completed` when every required step met its success criteria and each executed step has at least one recorded call; a journey with no executed step or no recorded call is `failed` with the reason `no observation`.
* Span data (structure, timing, database calls) and recorder data (payload shape, wire bytes) of the same call merge into one node.
* Microcks invocation deltas are compared with observed internal calls per dependency; mismatches are reported, never merged silently; a named shared instance makes the comparison `unreliable`.
* Unit tests: each correlation method, the merge, exclusive time, every cross-check outcome.

Details:
* Exclusive time subtracts overlapping child calls from a step's latency so nested time is not double counted (research Q6 finding).

References:
* [.copilot-tracking/research/2026-12-06/devoxx-green-api-flows-research.md](../../research/2026-12-06/devoxx-green-api-flows-research.md):
  * W1, W21, W26.

Dependencies:
* P04-T03, P04-T04, P05-T03

<!-- rpi:task id=P06-T02 -->
#### [ ] P06-T02: Detect flow signals and anchor them honestly

Goals:
* Signal detectors, registered as plugins, flag every promised anti-pattern with evidence, confidence, savings, assessability and an official anchor or an extension label.

Requirements:
* FR-013, FR-033, NFR-005; PRM-08, PRM-09, PRM-10; CFP wording rules.
* Anchor mapping (binding; titles quoted verbatim from the official README and checked against it during implementation):

  ```text
  kind                        anchor                                                                  relation  extension
  n_plus_one                  US05 "Choose the correct API based on use case"                         related   true
  sql_n_plus_one              Creedengo GCI72 (static rule), no APIGreenScore rule                    related   true
  duplicate_call              DE02 "Use Cache"                                                        covered   false
  over_fetching               US04 "Optimize queries to limit the information returned to -          covered   false
                              what is strictly necessary"; DE08 "Implemented filtering mechanism
                              to limit payload size"
  uncached_exchange           DE03 "Use the cache efficiently to avoid useless resources consumption" covered   false
  polling                     AR01 "Use Event Driven Architecture"                                    covered   false
  parallelisable_sequential   none (latency only)                                                     none      true
  uncompressed_exchange       README-listed compression rule (listed, not scored); its exact title is  listed    true until
                              copied from the official README before use                                        verified
  ```

* Until the compression title is copied verbatim from the official README and checked, `uncompressed_exchange` is labelled an analyzer extension.

* A signal carries every anchor of its row in `anchors`; `relation` is `covered` when the rule addresses the anti-pattern, `related` when it only touches it, `listed` for a README-listed rule without ID or score.

* `sql_n_plus_one` runs only when database spans exist (spike-gated, PRM-09); otherwise the report says "not assessable" and points to Creedengo GCI72.
* "Fields used" means fields whose values reach a later request or the journey's response (lineage through keyed hashes); the dashboard shows this definition, and over-fetching on a field used only inside the orchestrator is a known false-positive case reported with medium confidence.
* `uncompressed_exchange` and `uncached_exchange` rest on client-side evidence (no `Accept-Encoding`, an `ETag` or `Cache-Control` never reused) plus the local gzip estimate; server-side evidence on Microcks mocks is "not assessable" unless the spike shows Microcks behaves like the real service.
* Each signal has savings in calls, bytes and milliseconds; parallelisation is reported as latency only.
* Unit tests per kind on synthetic fixtures, each with a negative case.

Details:
* Official coverage and gaps: research W14; the framework has no rule for N+1, batching or parallel calls, so those are analyzer extensions (CFP wording rules).
* The per-endpoint polling heuristics of [scripts/architecture_rules.py](../../../scripts/architecture_rules.py) (`_eda_migration_advisor`) can be cited as complementary AR01 evidence (research C8).
* Endpoints scored green one by one (diagram 1) and orchestrator calls that ignore gzip or `ETag` are exactly the narrative "endpoints green, journey not".

References:
* [scripts/architecture_rules.py](../../../scripts/architecture_rules.py): `_eda_migration_advisor`, `evaluate_AR01`.
* [docs/cfp/devoxx-france-2027.md](../../../docs/cfp/devoxx-france-2027.md): wording rules in section 1.
* [.copilot-tracking/research/2026-12-06/devoxx-green-api-flows-research.md](../../research/2026-12-06/devoxx-green-api-flows-research.md):
  * W13 to W15.

Dependencies:
* P06-T01

<!-- rpi:task id=P06-T03 -->
#### [ ] P06-T03: Compute the per-journey footprint

Goals:
* Each completed journey has energy and CO₂e estimates with value, low and high bounds, physical metrics first, and an explicit statement of what is excluded.

Requirements:
* FR-014, NFR-004; PRM-11, PRM-35.
* Network energy uses wire bytes in decimal GB; the season-1 `bytes_to_wh` (GiB) stays unchanged for the 123-point model and the difference is documented.
* Server energy uses exclusive time of measured real components only; mocked dependencies contribute calls and bytes, and energy only through `methodology.mock_wh_per_call` (default 0).
* Each coefficient carries a value, a low and a high bound and a source; low and high come from the published spread of the cited coefficient set; carbon intensity cites its source and year and can be overridden.
* Embodied emissions are excluded and the report calls the figures an SCI-inspired operational estimate, stating the deviation from ISO/IEC 21031.
* The methodology states that the completed-journey unit follows Green Software Foundation guidance that is still a draft, not endorsed (CFP wording rule, PRM-35).
* Before P02-T04 fixes the defaults, each coefficient's source and unit convention (decimal GB or GiB) is read and recorded; when a source states no convention, the methodology records the assumption and its effect (about 7 %).
* Unit tests: units, ranges, the mock rule, no double counting.

Details:
* SCI framing and coefficient sources: research W1 to W5; bytes-based network energy is "an acknowledged weak proxy" (research W3) and published values range from 0.06 to 0.81 kWh/GB (research W4); IEA factors carry redistribution limits (research W5).

References:
* [scripts/green-api-auto-discover.py](../../../scripts/green-api-auto-discover.py): `bytes_to_wh`, `seconds_to_wh`, `DEFAULT_NETWORK_KWH_PER_GB`.
* [.copilot-tracking/research/2026-12-06/devoxx-green-api-flows-research.md](../../research/2026-12-06/devoxx-green-api-flows-research.md):
  * W1 to W5.

Dependencies:
* P02-T04, P06-T01

<!-- rpi:task id=P06-T04 -->
#### [ ] P06-T04: Run the season-1 endpoint score as the endpoints stage

Goals:
* The first stage of `greenapi run` scores the target's endpoints with the unchanged season-1 analyzer, inside the run folder, and the journeys report carries its summary, so the dashboard can show "endpoints green, journey not".

Requirements:
* FR-021, NFR-003, NFR-007; D2; PRM-16, PRM-17, PRM-32.
* The stage calls [scripts/green-api-auto-discover.py](../../../scripts/green-api-auto-discover.py), unchanged, as a subprocess with `--target`, `--swagger` when `target.openapi` is set, `--methods get`, `--repeat`, `--appname`, `--output-dir <run>/endpoints` and `--skip-dashboard`, plus `--adr-dir` when ADRs are configured, and `--skip-spectral` unless a `spectral` executable is on PATH, so no `npx` or `npm` install is ever triggered; the Spectral status (`ok` or `skipped`) is recorded.
* Bearer token: when `target.auth.bearer_env` is set, the child is started through a bootstrap (`python -c` with `runpy.run_path` on the unchanged script) that reads the token from that environment variable inside the child and adds `--bearer` to the child's in-memory `sys.argv`, so no process command line carries the token; the token is sent only to a target whose host is in `safety.allow_hosts`, because the season-1 analyzer does not verify TLS certificates (disclosed in P12-T02).
* The target and specification URLs must be in `safety.allow_hosts`; the stage never passes `--enable-geoip`.
* The endpoint gate compares the report total with `endpoints.min_score` (P02-T03; `null` means no endpoint gate) and returns gate outcome 1 when it is lower; the season-1 threshold file is left as it is. An analyzer run that writes no report maps to exit 5 when the specification is missing or invalid and to exit 6 otherwise; accepted-ADR failures in its ADR block reach gate outcome 2 through P08-T02.
* The `endpoints` block of the journeys report holds status, total, maximum, `min_score`, the Spectral status, per-endpoint rule results taken from `green_score.endpoint_rules`, and the paths of the season-1 report and dashboard.
* "Green" is defined once and shown in the dashboard: the total is at least `endpoints.min_score` (or the documented demo threshold) and each endpoint passes the season-1 rules that apply to it; the definition is confirmed against real season-1 output during implementation.
* Tests: the season-1 outputs produced through the stage match the P02-T05 goldens; with Spectral absent and `npx` and `npm` stubbed, no install is attempted; a fake analyzer that prints `sys.orig_argv` proves the token is absent from its command line; a target outside the allow-list is refused.
* The season-1 dashboard is rendered into `<run>/endpoints/index.html` with [scripts/generate-dashboard.py](../../../scripts/generate-dashboard.py) and the [dashboard/index.save.html](../../../dashboard/index.save.html) template, so the repository's [dashboard/index.html](../../../dashboard/index.html) is never overwritten by `greenapi`.
* Exit code 1 of the analyzer is ambiguous (below its threshold file's `minScore`, or an error): the stage reads the written report instead of trusting the code.

Details:
* The analyzer's `--methods` default is `get,post,put,patch,delete` although its help says `get`; passing `--methods get` keeps replay safe (NFR-007).
* Without `--skip-dashboard`, the analyzer writes `dashboard/index.html` at the repository root whatever the output folder.

References:
* [scripts/green-api-auto-discover.py](../../../scripts/green-api-auto-discover.py): argument parser, dashboard generation and threshold exit codes in `main`.
* [scripts/generate-dashboard.py](../../../scripts/generate-dashboard.py): `--report`, `--template`, `--output`, `--adr-report`.

Dependencies:
* P02-T02, P02-T04, P02-T05

<!-- rpi:phase id=P07 -->
### [ ] P07: Recommend, simulate and compare

Goals:
* Turn signals into exact, quantified recommendations, prove their contract-level effect on Microcks before any code is written, and compare the simulation with the measured result once the fix lands.

Dependencies:
* P06; P04-T03.

Changes in the map: analysis and gate (recommendations, simulation, comparison), the observers (contract variants in Microcks), and the ecosystem (the batch-call ADR template).

<!-- rpi:task id=P07-T01 -->
#### [ ] P07-T01: Generate quantified recommendations and the optimised call plan

Goals:
* Each signal yields an actionable recommendation with exact parameters, expected savings, priority and an ADR template, and the journey's observed dependency calls are rewritten into an optimised call plan.

Requirements:
* FR-015; PRM-12.
* Recommendations follow the `recommendation` shape of the P02-T04 contract (for example the field list for `fields`, the ids for a batch call).
* ADR template per signal kind (binding): `n_plus_one` → new `templates/adr/0012-batch-calls-us05.md`; `duplicate_call` and `uncached_exchange` → [templates/adr/0003-etag-caching-strategy.md](../../../templates/adr/0003-etag-caching-strategy.md); `over_fetching` → [templates/adr/0005-fields-filtering-de08.md](../../../templates/adr/0005-fields-filtering-de08.md); `polling` → [templates/adr/0007-events-over-polling-ar01.md](../../../templates/adr/0007-events-over-polling-ar01.md); `uncompressed_exchange` → [templates/adr/0004-gzip-compression-middleware.md](../../../templates/adr/0004-gzip-compression-middleware.md); `sql_n_plus_one` → none (the recommendation names Creedengo GCI72); `parallelisable_sequential` → none (latency only, stated).
* This task creates `templates/adr/0012-batch-calls-us05.md` as a narrative ADR with `verifies: []` and its row in [templates/adr/README.md](../../../templates/adr/README.md); P08-T02 adds its `journey_budget` check (`forbid: [n_plus_one]`).
* A test checks that every signal kind yields its mapped template or the stated "none".
* Two Arazzo 1.0.1 call plans are written under `plans/`: the baseline plan (dependency calls as observed) and the optimised plan (N+1 collapsed into a batch call, `fields` added, identical calls removed, compression requested, conditional requests with `If-None-Match`), following `simulation.apply`.
* Unit tests for each recommendation kind and for the plan rewrite.

Details:
* ADR templates exist for pagination, ETag, compression, fields, observability and events: [templates/adr/0002-mandatory-pagination-de11.md](../../../templates/adr/0002-mandatory-pagination-de11.md), [templates/adr/0003-etag-caching-strategy.md](../../../templates/adr/0003-etag-caching-strategy.md), [templates/adr/0004-gzip-compression-middleware.md](../../../templates/adr/0004-gzip-compression-middleware.md), [templates/adr/0005-fields-filtering-de08.md](../../../templates/adr/0005-fields-filtering-de08.md), [templates/adr/0006-observability-endpoints.md](../../../templates/adr/0006-observability-endpoints.md), [templates/adr/0007-events-over-polling-ar01.md](../../../templates/adr/0007-events-over-polling-ar01.md).
* The batch-call template is new (0012); no template applies to SQL N+1 or to parallelisation.

References:
* [templates/adr/README.md](../../../templates/adr/README.md): ADR catalogue and checkers.

Dependencies:
* P06-T02, P05-T01

<!-- rpi:task id=P07-T02 -->
#### [ ] P07-T02: Produce the optimised contract variant in Microcks

Goals:
* For each dependency with signals, the tool writes an OpenAPI overlay and the patched contract (a `fields` parameter, a batch operation, `ETag` headers) with examples, and imports it into Microcks as a separate version next to the original.

Requirements:
* FR-016, FR-008, NFR-006; PRM-12.
* The variant version follows `simulation.variant_version` (for example `1.0-optimised`); the demo configuration names it "v2 optimisé" to match diagram 3; the original stays available.
* The patched contract is bundled into one file before upload.
* Examples come from the contract's own examples and schemas or from synthetic recordings; captured real values only when body capture was explicitly enabled.
* Unit tests: overlay, patched contract, bundling, version naming.

Details:
* Microcks serves each name and version as a separate service (research W20).
* Diagram 2 labels this step "Microcks v2"; it means the contract's optimised version, not Microcks 2.0 (follow-up for the CFP track).

References:
* [docs/cfp/diagrams/03-architecture.svg](../../../docs/cfp/diagrams/03-architecture.svg): "v1" and "v2 optimisé".
* [.copilot-tracking/research/2026-12-06/devoxx-green-api-flows-research.md](../../research/2026-12-06/devoxx-green-api-flows-research.md):
  * W20.

Dependencies:
* P04-T03, P07-T01

<!-- rpi:task id=P07-T03 -->
#### [ ] P07-T03: Replay both plans on Microcks and report deltas

Goals:
* The baseline plan replays against the original mocks and the optimised plan against the variant, with the same runner and measurement path, and the report shows like-for-like before and after calls, bytes, time and footprint labelled as simulated on mocks.

Requirements:
* FR-016, NFR-004; PRM-12.
* Same runner, same Microcks instance and same recorder path for both plans.
* The `simulation` block lists what is not modelled (orchestrator CPU, real database, network topology) and gives footprint deltas with low and high bounds.
* Unit tests for the delta computation on fixtures.

Details:
* The orchestrator is not changed: the simulation replays the dependency call plans directly on Microcks; the Lab then applies one change in code and compares (P07-T04).

References:
* [.copilot-tracking/plans/2026-12-06/devoxx-green-api-flows-plan.md](../2026-12-06/devoxx-green-api-flows-plan.md):
  * P06-T03 and the PC-047 disposition (simulation method).

Dependencies:
* P07-T02, P05-T03

<!-- rpi:task id=P07-T04 -->
#### [ ] P07-T04: Compare two runs

Goals:
* `greenapi compare` and the gate show what changed between two runs: baseline against current journey metrics, and the simulated delta against the measured delta after a fix.

Requirements:
* FR-017; PRM-13, PRM-14.
* Comparison by journey id and dependency operation; metrics, signals appeared and disappeared, budget status, and for a simulated run followed by a fixed run, the gap between simulated and measured deltas as a percentage.
* Output as text, `--json`, and a `comparison` object reused by the dashboard (P09-T03) and the regression gate (P08-T01).
* Unit tests on fixture pairs, including runs with different journeys.

Details:
* The Lab's step 4 checkpoint "Budget respecté en local", its goal "comparer la simulation à la réalité", and the "pipeline qui échoue, puis passe" demo all rely on this comparison.

References:
* [docs/cfp/devoxx-france-2027.md](../../../docs/cfp/devoxx-france-2027.md): Lab outline, step 4.

Dependencies:
* P07-T03, P02-T04

<!-- rpi:phase id=P08 -->
### [ ] P08: Gate journeys in CI

Goals:
* A journey that exceeds its budget or regresses against a baseline fails the build with a documented exit code, an ADR can verify the budget, and ready-made CI templates run the whole pipeline with Microcks and a local Collector.

Dependencies:
* P06, P07-T04, P09-T01.

Changes in the map: analysis and gate (verdict), the changed `adr_rules.py`, and the CI templates.

<!-- rpi:task id=P08-T01 -->
#### [ ] P08-T01: Evaluate budgets, regressions and the verdict

Goals:
* Each journey's budget passes or fails with reasons, regressions against a baseline report are detected, and the run ends with one verdict and one exit code.

Requirements:
* FR-018, NFR-002; PRM-14, PRM-16, PRM-36; D9.
* Budget rules from `budgets.<journey>`: `max_calls`, `max_wire_kb`, `max_latency_ms`, `max_carbon_g` (applied to the high bound), `forbid` (signal kinds), `regression` (percentages against the baseline).
* In the `ci` and `lab` profiles, rules that depend on timing (`max_latency_ms`, and `max_carbon_g` because server energy uses time) are advisory unless `budgets.<journey>.enforce_timing` is true; the demo budget gates on calls, kilobytes and forbidden signals, which are deterministic (NFR-002).
* Only signals at or above `analysis.min_confidence` (default `high`) count for `forbid`.
* The baseline is the journeys report given by `--baseline` or `ci.baseline` (a committed file by default); without one, regression rules pass with a notice, except in strict mode, where a missing or unreadable baseline marks the report partial (exit 4) unless `ci.allow_no_baseline` is true.
* Projected budget: for each simulated journey, the budget is also evaluated on the projected after-state (journey metrics minus the simulated delta) and written as `simulation.projected_budget` (`would_pass` or `would_fail`, with the rules), labelled "projected from simulation" and never changing the exit code; this is the verdict diagrams 2 and 3 show for the optimised contract.
* Strict mode (`ci.strict`, default in the `ci` profile): a missing or partial observer marks the report partial and returns exit 4 unless the configuration allows it.
* A `failed` journey fails the verdict with exit 3, or exit 4 in strict mode when the reason is `no observation`; a test covers a recording command that never reaches the target.
* The `verdict` block lists every failed rule; the exit code follows the P02-T02 contract.
* Unit tests: each rule, the confidence filter, the no-baseline case, strict mode, exit-code combination.

Details:
* No composite journey score (D9): the verdict is the budget, with physical metrics first.

References:
* [green-score-threshold.json](../../../green-score-threshold.json): season-1 `minScore`, combined in the same verdict through the endpoints stage.

Dependencies:
* P06-T02, P06-T03, P07-T04, P02-T03

<!-- rpi:task id=P08-T02 -->
#### [ ] P08-T02: Add the `journey_budget` ADR checker and template

Goals:
* An accepted ADR of kind `journey_budget` verifies a journey's budget against the latest journeys report, and the season-1 analyzer treats it as "not verified" rather than failing.

Requirements:
* FR-018, NFR-003; PRM-15.
* `CHECKERS` in [scripts/adr_rules.py](../../../scripts/adr_rules.py) gains `journey_budget` with parameters `journey`, `max_calls`, `max_wire_kb`, `max_latency_ms`, `max_carbon_g`, `forbid`; the journeys report reaches it through the checker context.
* Without journey data (for example when the season-1 analyzer evaluates ADRs alone), a `journey_budget` check is recorded as not verified with a reason; an accepted ADR whose checks are all not verified is reported with the existing `skipped: true` state and that reason, so the season-1 summary, `score_pct`, dashboard and `--fail-on-adr-violation` count it neither passed nor failed; in an ADR that mixes check kinds, only the verifiable checks decide `ok`. This replaces the "Checker inconnu" failure an unknown kind gets today.
* Additive changes only: `AdrCheckResult` gains `verified: bool = True` and `evaluate_adrs` an optional `journeys` keyword argument that feeds the checker context; existing callers are unaffected.
* Test: a season-1 analyzer run on the fixture templates plus one accepted `journey_budget` ADR keeps exit 0 with `--fail-on-adr-violation` and the P02-T05 golden summary for the other ADRs.
* `greenapi gate` evaluates `journey_budget` ADRs with the run's journeys report; a failed one is an ADR failure (exit 2).
* The `adr` block of the journeys report merges the season-1 ADR results from the endpoints stage and the `journey_budget` results, each with its origin.
* New template `templates/adr/0011-journey-budget.md`; [templates/adr/README.md](../../../templates/adr/README.md) gains the checker row; the `journey_budget` check (`forbid: [n_plus_one]`) is added to `templates/adr/0012-batch-calls-us05.md` (created by P07-T01).
* The P02-T05 goldens for existing ADR templates are unchanged; tests cover pass, fail and not verified.

Details:
* Today an unknown `kind` makes the ADR fail (`evaluate_adrs`), so this checker must exist before any user adds such an ADR.
* `greenapi` loads `scripts/adr_rules.py` by path with `importlib.util`, since the folder is not a package.

References:
* [scripts/adr_rules.py](../../../scripts/adr_rules.py): `CHECKERS`, `evaluate_adrs`, `AdrCheckResult`, `_cli`.
* [templates/adr/0010-adr-ci-gate.md](../../../templates/adr/0010-adr-ci-gate.md): front-matter style.

Dependencies:
* P08-T01, P02-T05

<!-- rpi:task id=P08-T03 -->
#### [ ] P08-T03: Ship the CI templates

Goals:
* A GitHub Actions template runs `greenapi run --profile ci` with run-scoped Microcks and Collector and fails on the verdict, and documented snippets do the same on Azure DevOps and GitLab CI.

Requirements:
* FR-027, NFR-006, NFR-008, NFR-014; PRM-14, PRM-18, PRM-31.
* `templates/ci/greenapi-journeys.yml`: triggered by `pull_request` (never `pull_request_target`), so forks get no secret; `permissions: contents: read` and no write step; actions and images pinned; Python and JDK setup; build of the target; `greenapi run --profile ci`; the dashboard, `journeys-report.json` and `summary.md` uploaded, never raw recordings or traces; `summary.md` appended to the job summary; the baseline taken from a committed file or a default-branch artefact.
* Azure DevOps and GitLab snippets in the CI guide (P12-T02).
* The job has `timeout-minutes: 15` as a hard stop, caches the pinned images between runs, and its measured duration is compared with the 10-minute target of NFR-010 (P12-T01).
* The template does not copy the threshold step of [templates/ci/green-score.yml](../../../templates/ci/green-score.yml), which reads keys the report does not contain (research C12).
* A test runs the template's command on fixtures; the full run is exercised by P11-T04.

Details:
* GitHub-hosted runners provide Docker, so `greenapi` starts its own run-scoped containers.

References:
* [templates/ci/green-score.yml](../../../templates/ci/green-score.yml): existing template style.
* [docs/CI-INTEGRATION.md](../../../docs/CI-INTEGRATION.md): where the snippets go.

Dependencies:
* P08-T01, P09-T01

<!-- rpi:phase id=P09 -->
### [ ] P09: Build the restitution dashboard

Goals:
* Every run is restituted in one self-contained HTML file that reads in French or English, offline, on stage and as a CI artefact, and `greenapi serve` lists past runs and compares two of them, so the audience, the Lab participants and the CI reviewers see the same truth.

Dependencies:
* P02-T04; P06 and P07 for real content (fixtures allow work to start earlier).

Changes in the map: the dashboard.

<!-- rpi:task id=P09-T01 -->
#### [ ] P09-T01: Render the run dashboard and the Markdown summary

Goals:
* `dashboard.html` and `summary.md` are rendered from `journeys-report.json` and `run.json`, showing what the talks promise in the order a reader needs it.

Requirements:
* FR-019, FR-020, NFR-004, NFR-005, NFR-006; D3; PRM-01, PRM-11, PRM-17, PRM-20, PRM-32, PRM-35, PRM-36.
* Views, in this order: verdict and exit code; "endpoints against journey" panel (season-1 score and per-endpoint green status next to journey metrics, with a link to `endpoints/index.html`); per-journey physical metrics, then energy and CO₂e with low and high bounds; call tree per step with correlation badges and repeated calls grouped; signals with evidence, confidence, savings, anchor title verbatim with attribution or the "analyzer extension" label, recommendation and ADR template; generated Arazzo (read-only, runtime expressions highlighted, downloadable); simulation before and after with the "simulated on mocks" label, the not-modelled list and the projected budget labelled "projected from simulation"; budgets and regressions; methodology and provenance (functional unit with the Green Software Foundation draft qualifier, coefficients, sources, units, exclusions, versions and digests, observer status).
* A banner states "rapport pré-généré" / "pre-generated report" when `run.fallback` is true, and "observation incomplète" when `run.partial` is true.
* No raw secret and no captured value appear unless body capture was enabled.
* Renderers are `Renderer` plugins; `greenapi report RUN_DIR` renders again from the stored JSON.
* Tests: a snapshot of each view on fixtures, the fallback and partial banners, the projected-budget label, the absence of masked values.

Details:
* Follow the existing embedding pattern (JSON embedded in a template placeholder, research C19) but in a new template; [dashboard/index.html](../../../dashboard/index.html) stays unchanged (D3).
* The call tree is drawn as inline HTML and SVG, without an external library.

References:
* [scripts/generate-dashboard.py](../../../scripts/generate-dashboard.py): placeholder embedding (`PLACEHOLDER`, `CREEDENGO_PLACEHOLDER`, `ADR_PLACEHOLDER`).
* [docs/cfp/diagrams/02-workflow-analyse.svg](../../../docs/cfp/diagrams/02-workflow-analyse.svg): promised before and after panel and verdict.

Dependencies:
* P02-T02, P02-T04

<!-- rpi:task id=P09-T02 -->
#### [ ] P09-T02: Make the dashboard bilingual, accessible and offline

Goals:
* The dashboard switches between French and English, works without network, reads with a keyboard and a screen reader, and prints cleanly.

Requirements:
* NFR-013; D3.
* French by default (`report.lang`), English through a toggle; every text has both languages; numbers and dates follow the locale.
* One file, no CDN or remote font; the existing dashboard's lazy `html2canvas` load from a CDN is not copied.
* Keyboard navigation through every view; pass and fail never conveyed by colour alone (icon and text); contrast at WCAG 2.2 AA level for text.
* A print stylesheet keeps the verdict, metrics, signals and simulation on paper.
* Tests, in pure Python with no Node.js: both languages complete (the dictionary parsed, no missing key); no `http` or `https` resource reference in the file; every interactive element reachable in document order with a visible label; every status icon paired with text; the palette's text contrast computed at 4.5:1 or more; a print stylesheet present; a manual screen-reader pass recorded once in the changes record.

Details:
* The i18n approach of [dashboard/i18n.partial.html](../../../dashboard/i18n.partial.html) and [scripts/apply-dashboard-i18n.py](../../../scripts/apply-dashboard-i18n.py) (FR/EN toggle, dictionary) can be reused as a pattern.

References:
* [dashboard/i18n.partial.html](../../../dashboard/i18n.partial.html): i18n engine and dictionary.
* [scripts/test-dashboard-i18n.py](../../../scripts/test-dashboard-i18n.py): existing i18n checks, as a pattern only, since it runs Node.js.

Dependencies:
* P09-T01

<!-- rpi:task id=P09-T03 -->
#### [ ] P09-T03: Serve run history and compare runs

Goals:
* `greenapi serve` lists past runs with their verdicts, opens each dashboard, compares two runs side by side and refreshes when a new run lands.

Requirements:
* FR-017, FR-020, NFR-008; D3; PRM-13, PRM-14.
* A stdlib read-only HTTP server over `reports/greenapi/`, bound to 127.0.0.1 by default; another address needs an explicit option and prints a warning.
* The index reads `index.json`; the comparison view uses the P07-T04 `comparison` object (baseline against current, simulated against measured).
* A new run appears without a restart (polling of `index.json`); `report.keep_runs` prunes old runs but never runs marked `fallback`.
* Tests: listing, comparison page, pruning, refusal of paths outside `reports/greenapi/`.

Details:
* [scripts/greenapianalyzer-server.py](../../../scripts/greenapianalyzer-server.py) shows the `ThreadingHTTPServer` pattern already used in the repository.

References:
* [scripts/greenapianalyzer-server.py](../../../scripts/greenapianalyzer-server.py): bridge server pattern.

Dependencies:
* P09-T01, P07-T04

<!-- rpi:phase id=P10 -->
### [ ] P10: Deliver the single-command pipeline and the guided experience

Goals:
* `greenapi run` chains every stage reliably with opinionated profiles, checks prerequisites before it starts, works offline after one prefetch, and helps a newcomer wire an existing API, so "une commande, un parcours, un verdict" holds on stage, in CI and in the Lab.

Dependencies:
* P04 to P09 for the stages it chains; P02 for the backbone.

Changes in the map: the `greenapi` CLI and configuration (orchestration, profiles, doctor, prefetch, init).

<!-- rpi:task id=P10-T01 -->
#### [ ] P10-T01: Orchestrate `greenapi run` with opinionated profiles

Goals:
* One command runs the stages in their fixed order, resumes from any stage, stops cleanly on failure or interruption, guides the user to the next step, and behaves as the chosen profile expects.

Requirements:
* FR-001, FR-003, NFR-002, NFR-015; D1; PRM-16.
* Preflight (the `doctor` checks relevant to the enabled stages) before any service starts; then a setup step starts the services, the recorder (which binds the egress routes, P04-T03) and the target before the first stage that needs them.
* `--only`, `--skip`, `--from`, `--to` and `--resume RUN_DIR` reuse the artefacts of an earlier run, including the raw data a failed run keeps (P02-T04); resuming from `record` records again; each stage has a timeout; teardown runs in reverse order on success, failure and Ctrl+C (exit 130); a lock file holding the process id and start time prevents two runs on the same port map and is reclaimed when its process no longer exists.
* After each stage, one line states the result, the key figure and the next command; the last line states the verdict, the exit code and the dashboard path.
* Profiles (binding names, values illustrative): `local` (defaults, warnings only when no budget), `demo` (bundled demo, deterministic inputs, French dashboard, `report.open: true`, `safety.allow_writes: true` and `safety.keep_recordings: true` because its hosts are loopback and its data synthetic), `ci` (strict, non-interactive, no browser, `--json` summary), `lab` (checkpoint-friendly output, offline expected, same write and recording settings as `demo`).
* Tests: the demo journey's `POST` replays under the `demo` profile; the `local` profile refuses a write to a host other than the run-scoped Microcks.
* Every default of every profile is documented and visible through `greenapi config show`.
* Tests: stage chaining, resume, interruption, lock, each profile's defaults.

Details:
* The demo needs no configuration file: the `demo` profile points to `samples/journey-demo/greenapi.yaml` (P11).

References:
* [scripts/start.sh](../../../scripts/start.sh): today's single-script pipeline, for user expectations.

Dependencies:
* P06-T04, P07-T03, P08-T01, P09-T01, P10-T02, P04-T06, P05-T02, P02-T03

<!-- rpi:task id=P10-T02 -->
#### [ ] P10-T02: Implement `greenapi doctor`

Goals:
* One command tells a speaker, a CI job or a Lab participant whether the machine is ready, and how to fix what is not.

Requirements:
* FR-022; PRM-22.
* Checks: Python version and PyYAML; container runtime installed and reachable; free ports of the port map; pinned images present locally; agent jar present with its checksum; JDK and Maven, or the demo's prebuilt image; disk space; host memory (warning under 8 GB) and the memory available to the container runtime (Docker or the Podman machine) against NFR-011; Spectral (optional).
* Each check prints pass, warn or fail with a one-line fix for Windows, macOS and Linux; `--json` for CI; exit 6 when a required check fails.
* Checks are registered in a registry, so the Lab kit adds its own under `greenapi doctor --lab` (P13-T01).
* Tests with simulated environments for each failure.

Details:
* Podman matters for participants whose company has no Docker Desktop licence.

References:
* [scripts/_container-runtime.sh](../../../scripts/_container-runtime.sh): runtime detection.

Dependencies:
* P04-T01, P04-T05

<!-- rpi:task id=P10-T03 -->
#### [ ] P10-T03: Implement `greenapi prefetch` and the offline bundle

Goals:
* After one prefetch, the demo, the CI template and the Lab run without network, and an offline bundle can be copied from a USB key when the room's Wi-Fi fails.

Requirements:
* FR-023, NFR-014; PRM-23.
* `greenapi prefetch` fills the P04-T01 artefact cache (pinned images by digest, agent jar with its checksum) and the entries of a bundle manifest; P11-T02 registers the demo image and the fallback runs, and P13-T01 the repository bundle and the Maven repository.
* `--export FILE` writes one archive (images saved with the runtime, agent jar, wheels of PyYAML and of the tool, demo image); `--import FILE` restores it; both check digests and checksums.
* An offline run is tested with the network disabled after the prefetch (P12-T01); unit tests cover an export and import round trip from a fixture manifest and the refusal of an entry whose digest or checksum does not match.

Details:
* The Lab promises "Images et dépendances téléchargées à l'avance avec le script fourni. Le lab fonctionne ensuite hors ligne."

References:
* [docs/cfp/devoxx-france-2027.md](../../../docs/cfp/devoxx-france-2027.md): Lab prerequisites.

Dependencies:
* P04-T01, P02-T04

<!-- rpi:task id=P10-T04 -->
#### [ ] P10-T04: Implement `greenapi init` for an existing API

Goals:
* A newcomer gets a working `greenapi.yaml` for their own API in minutes, with the exact zero-code wiring to apply.

Requirements:
* FR-024, FR-002; PRM-02, PRM-25.
* Detection: OpenAPI files, Arazzo files, HAR files, a Spring Boot project and its base-URL properties, Docker Compose files; each finding becomes a commented configuration entry; every detected dependency is written in `mock` mode, and `real` mode is an explicit edit (NFR-007).
* The generated file validates against the schema and runs `greenapi doctor` checks; it never contains secrets.
* The command prints the environment lines (dependency base URLs to egress routes, agent flag) in PowerShell and POSIX syntax.
* Tests on sample project layouts.

Details:
* This is the Lab's step 6 "brancher votre propre API" and the Tools-in-Action takeaway "Brancher l'analyse de parcours sur un service existant sans toucher à son code".

References:
* [samples/java-spring/pom.xml](../../../samples/java-spring/pom.xml): a Spring Boot layout to detect.

Dependencies:
* P02-T03, P04-T05

<!-- rpi:phase id=P11 -->
### [ ] P11: Build the demo application and make the talks ready

Goals:
* A realistic, deterministic insurance quote journey shows every promised signal live, has fixed variants for the before and after, runs in one command with timed cuts for each format, and survives a failure on stage.

Dependencies:
* P11-T01 can start after P02-T01; P11-T02 needs P05-T02, P06-T02, P06-T03 and P10-T03; P11-T03 needs P10-T01; P11-T04 needs P03 and P08-T03; P11-T05 needs P11-T03, P10-T02 and P10-T03.

Changes in the map: the demo orchestrator in `samples/journey-demo/`.

<!-- rpi:task id=P11-T01 -->
#### [ ] P11-T01: Build the demo orchestrator and its dependency contracts

Goals:
* A Spring Boot 3 orchestrator on Java 17 serves the quote journey ("parcours devis") by calling pricing, customers and documents dependencies mocked by Microcks and a local database, and exhibits the promised anti-patterns while each endpoint scores green on its own.

Requirements:
* FR-025, NFR-001, NFR-006; D4; PRM-02, PRM-08, PRM-19, PRM-32.
* Anti-patterns (diagram 1 shows the first four; the Conférence outline adds the others): pricing called once per quote line (N+1 HTTP); customers called twice with the same request (duplicate); documents returning about 200 KB of which three fields are used (over-fetching); the client polling `GET /devis/{id}/statut` until ready (polling); two independent calls made in sequence (parallelisable); calls without `Accept-Encoding` and without reuse of `ETag` (uncompressed and uncached); one repository query per line on H2 (SQL N+1, spike-gated).
* The orchestrator's own endpoints support gzip, `ETag`, `fields` and pagination, so the endpoints stage scores them green.
* Base URLs come from environment variables, the Java agent from a JVM flag, no tracing code in the sample; synthetic data only.
* Polling is deterministic: the quote becomes ready after a fixed number of status reads (a counter, not a clock).
* Dependency contracts with synthetic examples, including `ETag` and `Cache-Control` headers, live next to the sample.
* The orchestrator's port does not collide with Microcks, the Collector, the recorder or the existing samples.

Details:
* Existing samples are single-service (research C13); [samples/java-spring/pom.xml](../../../samples/java-spring/pom.xml) gives the Spring Boot 3.3.4 and Java 17 baseline.
* Dependency names follow diagrams 1 and 3 (Tarification, Clients, Documents); the paths `/tarifs`, `/clients` and `/documents` are this plan's illustrative choice, and `/devis` is the orchestrator's own resource.

References:
* [docs/cfp/diagrams/01-endpoint-vs-parcours.svg](../../../docs/cfp/diagrams/01-endpoint-vs-parcours.svg): promised anti-patterns.
* [samples/README.md](../../../samples/README.md): sample conventions.

Dependencies:
* P02-T01

<!-- rpi:task id=P11-T02 -->
#### [ ] P11-T02: Add fixed variants, the journey driver, golden files and packaging

Goals:
* The demo has a fixed variant per remedy, a script that plays the journey once, committed golden files, and a package that runs offline.

Requirements:
* FR-025, FR-026, NFR-002; PRM-12, PRM-19, PRM-24.
* Fixed variants selected by Spring profile or configuration, never by editing code on stage: batch pricing call, `fields` on documents, deduplicated customers call, `Accept-Encoding` and conditional requests, the two independent calls made concurrently, one batched repository query instead of one per line (shown only if the spike confirms database spans, PRM-09), and an event stream (`text/event-stream`) instead of polling.
* Golden files: the generated Arazzo, the baseline journeys report with exact call counts and decoded bytes and compressed wire bytes within ±1 %, generated with the pinned JDK, and the baseline used by the CI demo.
* Packaging: the demo image is built by a script in the sample, tagged with the tool version, pinned by digest in `versions.lock.json`, published to the public repository's container registry once P03-T01 exists and exported in the offline bundle until then; its networking follows the P01-T01 result, and JDK with Maven stays the documented path on a runtime where it fails; the orchestrator's heap and the service memory limits keep the total within NFR-011; `samples/journey-demo/greenapi.yaml` is the demo configuration; the image and the fallback runs are registered in the bundle manifest (P10-T03).
* A journey driver (for example `samples/journey-demo/play_journey.py`) plays the journey once through `GREENAPI_BASE_URL`, used by the `command` traffic source.

Details:
* Lab solution branches (P13-T03) start from these variants.

References:
* [samples/README.md](../../../samples/README.md): sample conventions.

Dependencies:
* P11-T01, P05-T02, P06-T02, P06-T03, P10-T03

<!-- rpi:task id=P11-T03 -->
#### [ ] P11-T03: Script the demo cuts, resume points and fallback reports

Goals:
* `greenapi demo` plays the Tools-in-Action (30 min), the Conférence (45 min) and the Lab flows with resume points, and falls back to pre-generated reports that are labelled on screen.

Requirements:
* FR-026, NFR-010, NFR-015; PRM-16, PRM-20, PRM-33, PRM-34.
* `--cut tia` and `--cut conf` follow the CFP outlines (record, mock and model, replay and analyse, simulate, gate) with pauses between stages for the speaker; `--cut lab` follows the Lab's six steps with a pause at each checkpoint, in 3 h and 2 h variants; `--from STAGE` resumes after a failure.
* The cuts show the season-1 result as one dashboard panel ("endpoints green"), without demonstrating season-1 features, so nothing from 2026 is replayed (PRM-33).
* `greenapi demo --make-fallback` produces one fallback run per cut from pinned inputs into `samples/journey-demo/fallback/` (committed, synthetic data only); `--fallback` copies them into the history with `run.fallback` set, so the dashboard banner states it; fallback runs are never pruned and are registered in the offline bundle manifest (P10-T03).
* A cue sheet per cut lists commands, expected outputs and timings.
* Tests: each cut runs on fixtures, `--from` resumes at the named stage, and `--fallback` runs show the banner.

Details:
* The CFP says "Plan B : des rapports générés à l'avance, signalés comme tels à l'écran" and "Démo minutée avec des points de reprise".
* The demo keeps body capture off and mocks its dependencies from the contracts' OpenAPI examples; on stage, the "Mocker" step shows those imported mocks, so the sentence "only structure and hashed values are kept" stays true (PRM-03).

References:
* [docs/cfp/devoxx-france-2027.md](../../../docs/cfp/devoxx-france-2027.md): Conférence and Tools-in-Action outlines.

Dependencies:
* P10-T01, P11-T02

<!-- rpi:task id=P11-T04 -->
#### [ ] P11-T04: Prepare the CI demo pull request pair

Goals:
* In the public repository, a pull request with the baseline orchestrator fails the journey budget and a second commit with the fix passes, so the gate is shown live and can be replayed.

Requirements:
* FR-026, FR-027; PRM-14, PRM-18.
* The pull request uses `templates/ci/greenapi-journeys.yml` against the committed baseline; its failing run shows exit 3 and the budget rule; the fixed commit passes.
* Both runs are kept as links in the cue sheets; their dashboards are downloadable artefacts.
* Fallback: if the public repository is not approved by 1 March 2027, the pair is shown from recorded runs of the `ci` profile (exit 3, then exit 0), labelled as such, and registered with the fallback runs of P11-T03.

Details:
* Matches the CFP storylines "la pull request de départ dépasse le budget du parcours et échoue. La version corrigée passe."

References:
* [docs/cfp/devoxx-france-2027.md](../../../docs/cfp/devoxx-france-2027.md): Conférence demo storyline, step 5.

Dependencies:
* P03-T02, P08-T03, P11-T02

<!-- rpi:task id=P11-T05 -->
#### [ ] P11-T05: Assemble the rehearsal kit

Goals:
* The speakers rehearse each format with measured timings, known failure drills and a final checklist.

Requirements:
* FR-026, NFR-010, NFR-015; PRM-20, PRM-29.
* Per format: a runbook, measured stage and total durations against NFR-010 and peak memory against NFR-011, and drills for Microcks down, Collector down, port taken, network lost, a process killed during a run (stale lock), and a fallback switch.
* Both speakers rehearse every cut, so either can run any demo alone.
* A day-before checklist: `greenapi doctor`, `greenapi prefetch`, demo run, offline run, Windows and macOS laptops, fallback runs present.

Details:
* The demo of the journey extension is promised for mid-March 2027 (PRM-29); the first full rehearsal is the evidence for it.

References:
* [docs/cfp/devoxx-france-2027.md](../../../docs/cfp/devoxx-france-2027.md): committee note on the mid-March demo.

Dependencies:
* P11-T03, P10-T02, P10-T03

<!-- rpi:phase id=P12 -->
### [ ] P12: Prove quality, document, register promises and release

Goals:
* End-to-end evidence, bilingual documentation, a script-checked promise register and a tagged release make the tool trustworthy for attendees and every CFP sentence verifiable before the event.

Dependencies:
* P11-T02 for the end-to-end subject; P12-T03 can start right after P02.

Changes in the map: CI templates, docs, Lab kit, promise register and public export (documentation, promise register, release).

<!-- rpi:task id=P12-T01 -->
#### [ ] P12-T01: Add end-to-end, offline, Windows and performance tests

Goals:
* Automated runs prove the whole chain on the demo, offline, on Windows, within the time and memory budgets.

Requirements:
* NFR-009, NFR-010, NFR-011, NFR-012; PRM-23, PRM-31.
* The end-to-end test asserts the demo's call and byte counts, that each promised signal appears in the baseline and disappears in the matching fixed variant, the polling count, the simulation deltas, that the `endpoints` block of the baseline and fixed runs is green by the P06-T04 definition, and the gate's failing then passing exit codes.
* Stage durations and peak memory are recorded and compared with NFR-010 and NFR-011; call counts and decoded bytes must match exactly, compressed wire bytes within ±1 % (P11-T02 goldens).
* An offline run (network disabled after the prefetch) succeeds; a Windows run (PowerShell, Docker Desktop or Podman) succeeds.
* The test skips with a clear message without a container runtime.

Details:
* Runs in the public CI on Linux (P03-T01) and on a speaker's Windows laptop before release.

References:
* [scripts/check-promises-coverage.py](../../../scripts/check-promises-coverage.py): the season-1 check this test does not replace.

Dependencies:
* P11-T02, P10-T01, P10-T03

<!-- rpi:task id=P12-T02 -->
#### [ ] P12-T02: Document the tool in French and English

Goals:
* Users find how to run, configure and extend `greenapi`, how each number is computed and what the tool does not do, in French and in English.

Requirements:
* FR-028, NFR-004, NFR-005; PRM-10, PRM-11, PRM-18, PRM-35.
* Pages: quick start (demo in one command), usage of every command, configuration reference generated from the JSON Schema, profiles, plugin guide, methodology (completed-journey unit following Green Software Foundation guidance that is still a draft, not endorsed; units in decimal GB, coefficients and ranges, no double counting, embodied exclusion and the ISO/IEC 21031 deviation), Arazzo subset reference (P05-T01), CI guide with Azure DevOps and GitLab snippets, troubleshooting, data protection, legacy-label disclosure (DE01, US07, LO01 and DE06 used with meanings other than the official ones; 206 and BIN01 have no official ID), each label checked against the official grid before publication.
* The season-1 and troubleshooting pages warn that the season-1 analyzer measures every HTTP method by default and recommend `--methods get` against shared environments.
* Official APIGreenScore titles quoted unchanged with attribution.
* The data-protection and troubleshooting pages state that the season-1 analyzer does not verify TLS certificates, so `greenapi` sends a bearer token only to allow-listed hosts.
* French under `docs/greenapi/`, English under `docs/international/greenapi/` (dedicated folders, so the export can name them); [README.md](../../../README.md) gains a `greenapi` section.

Details:
* The disclosure facts come from research W15 and the approach (disclose, do not rename) from DGF-001 D5; the wording is written in this task; mounting the Docker socket stays discouraged.

References:
* [docs/HOWTO.md](../../../docs/HOWTO.md), [docs/french/HOWTO.md](../../../docs/french/HOWTO.md), [docs/international/HOWTO.md](../../../docs/international/HOWTO.md): language convention.
* [docs/international/CI-INTEGRATION.md](../../../docs/international/CI-INTEGRATION.md): English CI guide.

Dependencies:
* P10-T01, P08-T03

<!-- rpi:task id=P12-T03 -->
#### [ ] P12-T03: Create the Devoxx promise register and its checker

Goals:
* Every Devoxx promise maps to requirements, artefacts and a verification, a script detects drift between the register and the CFP text, and a release check fails while any promise is unverified.

Requirements:
* FR-029; PRM-28.
* `docs/devoxx/promises.yaml` holds PRM-01 to PRM-36 with: a short quote from the CFP or a diagram, formats, requirements, owning tasks, artefact paths, a verification (a test identifier or a command and its expected exit code) and a status (`planned`, `spike-confirmed`, `implemented`, `verified`, or `not-applicable`).
* `not-applicable` takes a reason from a closed list (`lab-not-accepted`, `microcks-2-not-released`, `spike-failed`, `cut-line`) plus the user's approval (who and when) recorded in the register; release mode prints every such entry.
* A standalone checker (for example `scripts/check-devoxx-promises.py`): default mode checks that each quote still appears in [docs/cfp/devoxx-france-2027.md](../../../docs/cfp/devoxx-france-2027.md), [docs/cfp/devoxx-france-2027.en.md](../../../docs/cfp/devoxx-france-2027.en.md) or the diagrams, and that listed artefacts exist; `--release` also runs each verification and fails on any promise neither `verified` nor `not-applicable`.
* It prints a Markdown matrix to stdout or writes `docs/devoxx/promises.md` only with `--write`, never destructively by default.
* Exit codes: 0 when every promise is `verified` or an approved `not-applicable` (release mode) or when quotes and artefacts check out (default mode); 1 when a promise is unverified; 2 when a quote no longer appears in the CFP text or a diagram (drift).
* Tests: drift detection on an edited quote, each exit code, and no file written without `--write`.
* The AXA Summit matrix [docs/PROMISES-COVERAGE.md](../../../docs/PROMISES-COVERAGE.md) and [scripts/check-promises-coverage.py](../../../scripts/check-promises-coverage.py) stay untouched (P02-T05 golden).

Details:
* The committee note says "Chaque promesse de ces résumés sera suivie dans une matrice de couverture contrôlée par script avant l'événement".
* The spike-gated set and the conditional PRM-27, listed above the register in this plan, take their status from P01-T02.

References:
* [scripts/check-promises-coverage.py](../../../scripts/check-promises-coverage.py): season-1 precedent (path existence only).

Dependencies:
* P02-T01, P01-T02

<!-- rpi:task id=P12-T04 -->
#### [ ] P12-T04: Release a candidate, then `v1.0.0`, with pinned versions

Goals:
* A release candidate is available before the rehearsals and `v1.0.0` once the rehearsal evidence exists, each with a changelog, a pinned versions table and a container image, and the Lab and the talks use exactly the final tag.

Requirements:
* FR-031, NFR-009, NFR-014; PRM-18, PRM-29.
* `v1.0.0-rc1` by 15 March 2027 needs: unit, contract and end-to-end tests passed (a skipped container test does not count as passed, so the release machine has a container runtime), the offline run and the Windows run of P12-T01, `greenapi doctor` green on the release machine, the promise checker's default mode passing, and the export's secrets scan green.
* `v1.0.0`, between 22 March and 2 April 2027, also needs: the rehearsal evidence of P11-T05 within NFR-010 and NFR-011, the CI pair of P11-T04 (or its recorded fallback), the Lab branches and dry run (P13-T03, P13-T04) when the Lab is accepted, and the promise checker `--release` exiting 0.
* The image pins its Python base by digest and Spectral by exact version, the season-1 goldens run inside the built image, and templates pin actions by full commit SHA.
* [Dockerfile](../../../Dockerfile) (or a new image definition) includes the `greenapi` package; the season-1 entrypoint stays the default for existing users, and `greenapi` runs with `--entrypoint greenapi`; inside a container the tool cannot start sibling containers, so the image documents `services.microcks.url` and a user-run Collector.
* Each tag is exported to the public repository (P03-T02), after the licence gate of P03-T02.

Details:
* A `v1.0.x` patch is allowed until the event; the talks and the Lab use the last patch.

References:
* [Dockerfile](../../../Dockerfile): current image and entrypoint (`FROM python:3.11-slim`, `@stoplight/spectral-cli@6`).

Dependencies:
* P12-T01, P12-T02, P12-T03, P03-T02, P11-T04, P11-T05; P13-T03 and P13-T04 when the Lab is accepted

<!-- rpi:phase id=P13 -->
### [ ] P13: Prepare the Hands-on Lab

Goals:
* Participants run the method themselves (measure, simulate, fix, lock) on their laptops, offline, with a checkpoint and a solution branch at every step, in 3 h or in the 2 h variant, and leave able to apply it to their own API.

Dependencies:
* P13-T01 after P10-T01 to P10-T03 (shared with the talks); P13-T02 to P13-T04 only once the Lab is accepted (D6), after P11-T02.

Changes in the map: CI templates, docs, Lab kit, promise register and public export (Lab kit).

<!-- rpi:task id=P13-T01 -->
#### [ ] P13-T01: Build the Lab environment kit

Goals:
* A participant checks the laptop, imports the offline bundle and validates each checkpoint with one command, whether or not the room has network.

Requirements:
* FR-022, FR-023; PRM-21, PRM-22, PRM-23; D6.
* `greenapi doctor --lab` is checkpoint 0 ("Script de vérification au vert"): this task registers the Lab checks (offline bundle imported, repository and `lab/step-N` branches present, Maven repository or demo image present) and the "Environnement prêt" message.
* The Lab bundle adds, through the P10-T03 manifest, a git bundle of the repository (with its `lab/step-N` branches once P13-T03 creates them) and the Maven repository needed to build the demo offline (`mvn dependency:go-offline`).
* A checkpoint command (for example `greenapi lab check <step>`) verifies each step's expected state from the run history: first journey report generated; annotated signal list present; simulated delta displayed; budget respected locally; two local `ci`-profile runs, the baseline returning exit 3 and the fix exit 0 (the GitHub pair of P11-T04 is an optional extra); polling signal gone.
* USB offline bundles for Windows, macOS and Linux, produced by `greenapi prefetch --export`; prerequisites page (Docker or Podman, 8 GB target, Python 3.10+, Git, IDE, JDK and Maven or the prebuilt image).

Details:
* These pieces also secure the talks (doctor, offline), which is why they are built before the acceptance notice (D6).

References:
* [docs/cfp/devoxx-france-2027.md](../../../docs/cfp/devoxx-france-2027.md): Lab prerequisites and checkpoints.

Dependencies:
* P10-T01, P10-T02, P10-T03

<!-- rpi:task id=P13-T02 -->
#### [ ] P13-T02: Write the participant guide and the animator runbooks

Goals:
* A French participant guide walks through the six steps and two animator runbooks time the 3 h and 2 h variants.

Requirements:
* FR-030; PRM-21, PRM-26; D6.
* The guide follows the Lab outline (welcome and checks, measure, read signals, simulate, fix and compare, lock in CI with an ADR, event instead of polling or plug your own API), with expected outputs and screenshots of the dashboard.
* Runbooks: 3 h and 2 h timings (the 2 h variant drops the break and step 6), the two animators' roles, catch-up rules through solution branches.

Details:
* Starts when the acceptance notice arrives and ends four weeks later, by 26 March 2027 at the latest; the CFP publishes no notification date, so "early February" is an assumption owned by the user; if time is short, step 6 becomes a take-home exercise with its solution branch.

References:
* [docs/cfp/devoxx-france-2027.md](../../../docs/cfp/devoxx-france-2027.md): Lab outline and the 2 h variant.

Dependencies:
* P13-T01, P11-T02

<!-- rpi:task id=P13-T03 -->
#### [ ] P13-T03: Create the solution branches

Goals:
* Each Lab step has a branch with the expected state, so a participant who falls behind catches up in one checkout.

Requirements:
* FR-030; PRM-21, PRM-24.
* Branches per step (for example `lab/step-1` to `lab/step-6`), each passing its checkpoint command; step 4 implements the batch call, `fields`, cache and compression fixes in code; step 6 implements the event stream instead of polling.
* A test runs every checkpoint on every branch before the event.

Details:
* Branches derive from the P11-T02 variants, written as real code changes rather than profile switches, since participants edit code.

References:
* [docs/cfp/devoxx-france-2027.md](../../../docs/cfp/devoxx-france-2027.md): "Chaque étape a son point de contrôle et sa branche de solution".

Dependencies:
* P13-T02

<!-- rpi:task id=P13-T04 -->
#### [ ] P13-T04: Guide "plug your own API" and run a dry run with testers

Goals:
* Step 6 works on a participant's own API, and a full dry run with outside testers validates timings and failure points.

Requirements:
* FR-030, FR-024; PRM-25, PRM-26.
* A short guide based on `greenapi init` for Spring Boot APIs, with the limits stated (HTTP only, JVM agent for traces).
* One dry run of the 3 h variant with at least three testers on mixed operating systems, also timing the 2 h variant's cut points; findings fixed or documented before the event.

Details:
* Testers can come from AXA France colleagues; no business data is used.

References:
* [docs/cfp/devoxx-france-2027.md](../../../docs/cfp/devoxx-france-2027.md): Lab step 6.

Dependencies:
* P13-T03, P10-T04

<!-- rpi:phase id=P14 -->
### [ ] P14: (P1) Add a Microcks 2.0 Arazzo session adapter

Goals:
* When Microcks 2.0 Arazzo support is usable, let a Microcks workflow session verify and observe a journey, so the Conférence can show it as promised, while the P0 pipeline stays the same without it.

Dependencies:
* P04 to P08; external condition: a Microcks 2.0 release, or a build the maintainers recommend, with Arazzo workflow sessions.

Changes in the map: the observers (session support).

<!-- rpi:task id=P14-T01 -->
#### [ ] P14-T01: Spike Microcks 2.0 workflow sessions

Goals:
* Verified evidence shows how a session opens, how the orchestrator's outgoing calls are tagged and which verification or trace data can be read back.

Requirements:
* FR-032; PRM-27.
* The exact endpoints and headers are recorded before adapter code depends on them.

Details:
* Research records `x-microcks-session`, workflow sessions, verification and trace reading, with unverified endpoint paths from the draft PR (research W24); Sébastien Degodez builds the feature (research W25).

References:
* [.copilot-tracking/research/2026-12-06/devoxx-green-api-flows-research.md](../../research/2026-12-06/devoxx-green-api-flows-research.md):
  * W24, W25.

Dependencies:
* None within the plan (external condition of P14)

<!-- rpi:task id=P14-T02 -->
#### [ ] P14-T02: Implement the session adapter

Goals:
* The Microcks adapter can open a session per journey run, feed its observations into journey assembly next to traces and recordings, and show its verification in the dashboard.

Requirements:
* FR-032, NFR-003; PRM-27.
* `services.microcks.sessions: auto | off`; with `off` or Microcks 1.16, the journeys report is identical to the P0 report on the demo fixtures (test).

Details:
* Plugs into the correlation order of P06-T01 as an extra source.

References:
* [.copilot-tracking/research/2026-12-06/devoxx-green-api-flows-research.md](../../research/2026-12-06/devoxx-green-api-flows-research.md):
  * W24.

Dependencies:
* P14-T01, P06-T01

## User Decisions and Requirements

### Confirmed User Direction

* Plan the complete implementation of the tool and its ecosystem from the Devoxx France 2027 CFP (French and English), the promises made in the Conférence, the Tools-in-Action and the Hands-on Lab (request of 2026-12-16).
* Scope is Devoxx only and the API analysis and orchestration tool with Arazzo, Microcks and Green API; the AXA Summit workshop material is out of scope (request of 2026-12-16).
* The tool is "orienté", configurable, has a single entry point and a restitution dashboard (request of 2026-12-16).
* "Orienté" means all three at once: opinionated (works without configuration, conventions, one guided pipeline, configuration to override), journey-oriented (the business journey is the unit in the CLI, configuration and reports) and plugin-oriented (stages, observers, signal detectors are swappable) (answer to D1, 2026-12-16).
* The single entry point also runs the season-1 endpoint score with the existing analyzer, unchanged, and the same dashboard shows endpoint and journey results side by side (answer to D2, 2026-12-16).
* The restitution dashboard is a new self-contained HTML report per run (offline, CI artefact, French and English), plus `greenapi serve` for run history and run comparison; the existing dashboard stays unchanged and is linked (answer to D3, 2026-12-16).
* The demo orchestrator is Spring Boot 3 on Java 17 with Maven (answer to D4, 2026-12-16; the CFP names Spring Boot without a version and still says "à confirmer", which the CFP track updates).
* The tool, the demo and the Lab are published in a new public GitHub repository without the internal history, fed by an export script and a secrets scan; the GitHub organisation, the repository name and the licence are confirmed with AXA France (answer to D5, 2026-12-16).
* The speakers give about 3.5 days per week each to the tool until mid-March 2027; the plan holds as written, with the end-of-February go or no-go as the safety net (answer to D10, 2026-12-16).
* Carried forward from DGF-001 (answers of 2026-12-06): target Devoxx France 2027 (7 to 9 April 2027, CFP closes 10 January 2027); three proposals (Conférence 45 min, Tools-in-Action 30 min, Hands-on Lab 3 h with a 2 h variant); speakers Thierno Diallo and Sébastien Degodez; observation P0 = OpenTelemetry traces from a local Collector writing OTLP JSON files, a recording proxy and Microcks 1.16, P1 = Microcks 2.0 Arazzo session adapter; Arazzo replayed by a built-in stdlib runner, Redocly Respect only as a later fallback.
* Wording rules written in the CFP (section 1 of [docs/cfp/devoxx-france-2027.md](../../../docs/cfp/devoxx-france-2027.md)): official APIGreenScore titles quoted verbatim with attribution, signals without an official rule labelled analyzer extensions, SQL N+1 promised only if the spike confirms database spans (otherwise Creedengo GCI72), physical metrics first, energy and CO₂e as an SCI-inspired range that excludes embodied emissions.

### Planning Decisions and Feedback

| Group | Decision or feedback item | Status | Owner | Rationale or input needed | Evidence | Planning impact |
|-------|---------------------------|--------|-------|---------------------------|----------|-----------------|
| D1 | Meaning of "orienté" | confirmed: opinionated, journey-oriented and plugin-oriented at once | user | Answered 2026-12-16 ("Les trois à la fois") | request and answer of 2026-12-16 | FR-003, FR-033, NFR-016, NFR-017, P02, P10 |
| D2 | Scope of the single entry point | confirmed: journeys plus the season-1 endpoint score (existing analyzer, unchanged) in the same command and the same dashboard | user | Answered 2026-12-16 (option A) | CFP diagram 1; [scripts/green-api-auto-discover.py](../../../scripts/green-api-auto-discover.py); [docs/HOWTO.md](../../../docs/HOWTO.md) | FR-021, P06, P09, P10 |
| D3 | Form of the restitution dashboard | confirmed: new self-contained HTML report per run, plus `greenapi serve` for history and comparison | user | Answered 2026-12-16 (option A) | [scripts/generate-dashboard.py](../../../scripts/generate-dashboard.py); [dashboard/index.html](../../../dashboard/index.html) | FR-020, NFR-013, P09 |
| D4 | Demo orchestrator stack | confirmed: Spring Boot 3, Java 17, Maven | user | Answered 2026-12-16 (option A) | Lab abstract and diagram 3; [samples/java-spring/pom.xml](../../../samples/java-spring/pom.xml); research C13, W29 | FR-025, P11, P13 |
| D5 | Public repository home and analyzer licence | confirmed: new public GitHub repository without internal history, fed by an export script and a secrets scan; organisation, name and licence: input requested from AXA France | user (licence: AXA France legal) | Answered 2026-12-16 (option A); tracked `reports/` files describe internal APIs, so this repository's history must not be published | `git remote` (internal Azure DevOps); `git ls-files reports`; research W18 | FR-031, P03, PRM-18 |
| D6 | Lab material timing | proposed | agent | Build shared pieces now (doctor, prefetch, offline bundle, checkpoints) because they also secure the talks; write the participant guide and solution branches once the Lab is accepted | CFP Lab section; DGF-001 follow-up items | P13 |
| D7 | CLI name, package location and configuration format | proposed | agent | `greenapi` console script from a top-level `greenapi/` package; one `greenapi.yaml` validated by a JSON Schema; PyYAML is already the only runtime dependency | research C5, C18 | P02 |
| D8 | Relationship with DGF-001 | proposed | agent | This plan supersedes DGF-001 tool phases P01 and P03 to P09; DGF-001 keeps P02 (CFP) | [.copilot-tracking/plans/2026-12-06/devoxx-green-api-flows-plan.md](../2026-12-06/devoxx-green-api-flows-plan.md) | Sources, Follow-Up Items |
| D9 | No composite journey score in P0 | proposed | agent | The CFP promises metrics, signals, ranges and a budget verdict, not a score; a weighted score would be the least defensible figure on stage | CFP wording rules; DGF-001 P05-T04 | FR-018, Non-Goals |
| D10 | Speakers' capacity until mid-March 2027 | confirmed: about 3.5 days per week per speaker; the plan holds as written, with the end-of-February go or no-go as the safety net | user | Answered 2026-12-16 (option A) | Calendar section; critique PC-038 | Calendar, cut lines, PRM-29 |

## Planning Readiness and Next Step

| Field | Record |
|-------|--------|
| Planning execution and readiness | Complete and Ready: the standard critique ran (verdict Revise) and all 65 findings are resolved or accepted with a stated residual risk; D10 answered 2026-12-16 |
| Decision participation | user-owned (standalone invocation by the user, 2026-12-16); D1 to D5 and D10 answered on 2026-12-16; D6 to D9 proposed by the planner |
| Blockers | none for planning; P03 waits for AXA France's organisation, repository name and licence (requested by 6 January 2027, fallback rule from 1 March 2027) |
| Latest critique | [.copilot-tracking/reviews/plans/2026-12-16/devoxx-green-journey-tool-plan-critique.md](../../reviews/plans/2026-12-16/devoxx-green-journey-tool-plan-critique.md) with verdict Revise; all findings disposed in Critique Disposition |
| Relevant research | [.copilot-tracking/research/2026-12-06/devoxx-green-api-flows-research.md](../../research/2026-12-06/devoxx-green-api-flows-research.md) (C1 to C19, W1 to W29), reused without new research activation |
| Plan | `.copilot-tracking/plans/2026-12-16/devoxx-green-journey-tool-plan.md` |
| Changes-record role | `.copilot-tracking/changes/2026-12-16/devoxx-green-journey-tool-changes.md` is implementation evidence |
| Continuation owner | user |
| Required gates or confirmations | the user's go before implementation; AXA France's answers on D5 (organisation, repository name, licence) before P03; the APIGreenScore licence reading before the first public push |
| Next action | user gives the go, then `/rpi-implement` starting with P01 (time-boxed to 7 January 2027) and P02 |

## Goals

* Deliver every capability promised by the three Devoxx France 2027 proposals, traced promise by promise.
* One command, opinionated defaults, one configuration file, one verdict, one restitution dashboard.
* Zero code change in observed services, 100 % local, replayable in CI.
* A live demo that cannot fail silently: preflight, resume points, labelled fallback reports.
* An ecosystem attendees can reuse: public repository, CI template, offline Lab kit, bilingual documentation.

## Scope and Non-Goals

### In Scope

* The `greenapi` tool: configuration, single entry point, recorder, OpenTelemetry trace import, Microcks lifecycle, Arazzo generation and replay, journey analysis, footprint, recommendations, simulation, run comparison, gate, reports and dashboard.
* The ecosystem: demo application, demo cuts for the Conférence, the Tools-in-Action and the Lab, CI templates, ADR `journey_budget`, documentation in French and English, Devoxx promise register and checker, public repository, Lab kit.
* P1: Microcks 2.0 Arazzo session adapter once that feature is usable.

### Non-Goals

* Writing or submitting the CFP text (DGF-001 P02).
* AXA Summit workshop material, including [Axa Summit Workshop CFP.md](../../../Axa%20Summit%20Workshop%20CFP.md) and [docs/PROMISES-COVERAGE.md](../../../docs/PROMISES-COVERAGE.md).
* Rescoring or renaming the season-1 123-point model; changing the behaviour of existing scripts.
* Tracing backends (Jaeger, Tempo, APM), gRPC, GraphQL or AsyncAPI journeys, production monitoring, LLM-based workflow generation.
* A composite journey score (D9 proposed).
* Slide design and event logistics.

## Functional Requirements

* FR-001: A single entry point `greenapi` runs the configured pipeline end to end with one command and returns one verdict; each stage can also run on its own.
* FR-002: One configuration file `greenapi.yaml`, validated by a published JSON Schema, layered as built-in defaults, profile, file, environment, then flags; `greenapi config show` prints each effective value with its origin.
* FR-003: Opinionated and journey-oriented (D1): the bundled demo runs without configuration, file locations follow conventions, the endpoints stage then the seven journey stages always run in the same order, journeys are the unit of the CLI, configuration and reports, each stage reports its result and the next step, and errors say how to fix them.
* FR-004: Run-scoped services (Microcks, OpenTelemetry Collector) start with pinned images on Docker or Podman, wait for readiness, publish on loopback and stop in reverse order.
* FR-005: A recording proxy with ingress and egress routes writes HAR 1.2 with wire and decoded sizes, timings, headers, correlation data and the fields actually read, keeping values as keyed hashes.
* FR-006: The record stage accepts several traffic sources: a command (tests or a script), a manual session, an imported HAR, or an existing Arazzo workflow.
* FR-007: OpenTelemetry traces are imported from OTLP JSON Lines files and turned into span trees with HTTP client, server and database spans.
* FR-008: A Microcks adapter imports contracts and recorded examples without overwriting existing services, resolves mock URLs, reads invocation count deltas and cleans up.
* FR-009: Arazzo documents (1.0.x and a documented 1.1.0 subset) load, validate and evaluate; Spectral lints them when available.
* FR-010: Arazzo workflows are generated from recorded traffic, with data dependencies as runtime expressions.
* FR-011: A built-in runner replays workflows through the recorder with one `traceparent` per step, criteria, retries, `goto`, `dependsOn`, `timeout`, repetitions, an event-stream wait and a dry-run.
* FR-012: Journeys are assembled from runner, recorder, trace and Microcks data, with calls, fan-out, bytes, latency and exclusive time per completed journey.
* FR-013: Flow signals (N+1 HTTP, SQL N+1 when spans allow, duplicate calls, over-fetching, polling, parallelisable sequential calls, uncompressed exchanges, uncached exchanges) carry evidence, confidence, savings and an official anchor or an extension label.
* FR-014: Each completed journey has energy and CO₂e estimates with value, low and high bounds from disclosed coefficients.
* FR-015: Each signal yields a recommendation with exact parameters, savings, priority and an ADR template where one applies (mapping in P07-T01, with "none" and its reason otherwise); the observed dependency calls are rewritten into an optimised call plan.
* FR-016: The simulation imports an optimised contract variant into Microcks as a separate version, replays the baseline and optimised plans, and reports before and after deltas labelled as simulated.
* FR-017: Two runs can be compared (baseline against current, simulated delta against measured delta).
* FR-018: The gate evaluates journey budgets and regressions against a baseline, an ADR `journey_budget` can verify them, and documented exit codes fail CI.
* FR-019: Each run writes a folder with a manifest, a versioned journeys report, a Markdown summary and the dashboard.
* FR-020: A restitution dashboard, one self-contained HTML file per run (D3), shows the verdict, endpoints against journey, metrics, call tree, signals with their rules, the generated Arazzo, the simulation, budgets, methodology and provenance; `greenapi serve` lists past runs and compares two of them.
* FR-021: An endpoints stage runs the season-1 analyzer, unchanged, on the target's OpenAPI with safe defaults (`--methods get`), and the dashboard shows endpoint and journey results side by side (D2).
* FR-022: `greenapi doctor` checks prerequisites and prints fixes.
* FR-023: `greenapi prefetch` makes the tool and the demo work offline, including an exportable offline bundle.
* FR-024: `greenapi init` scaffolds a configuration for an existing API and prints the zero-code wiring (base URLs, agent flag).
* FR-025: A Spring Boot 3 demo application on Java 17 (D4) serves an insurance quote journey with pricing, customers and documents dependencies mocked by Microcks and a local database, shows the promised anti-patterns, scores green endpoint by endpoint and has fixed variants.
* FR-026: `greenapi demo` runs timed cuts for the Conférence, the Tools-in-Action and the Lab, with resume points and labelled fallback reports, and a demo pull request pair fails then passes in CI.
* FR-027: CI templates run the journey gate in GitHub Actions, with Azure DevOps and GitLab snippets.
* FR-028: Documentation in French and English covers usage, configuration, methodology, the Arazzo subset, CI, troubleshooting and data protection.
* FR-029: A Devoxx promise register maps every promise to requirements, artefacts and verifications, detects drift against the CFP text and fails a release check when a promise is not verified.
* FR-030: Lab material provides a participant guide, animator runbooks for 3 h and 2 h, checkpoint checks, solution branches and a guide to plug one's own API.
* FR-031: The tool, the demo and the Lab are published in a new public GitHub repository without the internal history, through an export script with an allow-list, a deny-list check and a secrets scan, under the licence chosen by AXA France (D5).
* FR-032: (P1) Microcks 2.0 Arazzo workflow sessions verify and observe a journey once that feature is usable.
* FR-033: Plugin-oriented (D1): stages, traffic sources, observers, signal detectors and report renderers implement documented interfaces and register in registries; built-in components use the same interfaces; third-party plugins load from the configuration or from Python entry points.

## Non-Functional Requirements

* NFR-001: Zero code change and minimal runtime.
  * Objective threshold or evaluation condition: Python 3.10+ with the standard library and PyYAML only, plus Docker or Podman; observed services change only environment variables or JVM flags.
* NFR-002: Automation and determinism.
  * Objective threshold or evaluation condition: every command runs non-interactively in CI; identical inputs give identical outputs; repeated demo runs give identical call and byte counts.
* NFR-003: Backward compatibility.
  * Objective threshold or evaluation condition: existing scripts, flags, reports, scores and dashboards are unchanged, checked against a golden baseline.
* NFR-004: Methodology transparency.
  * Objective threshold or evaluation condition: each energy or carbon figure carries coefficients, units, sources and a low and high range; physical metrics come first; nested time is not double counted; the exclusion of embodied emissions is stated as a deviation from ISO/IEC 21031.
* NFR-005: Licence compliance.
  * Objective threshold or evaluation condition: official APIGreenScore titles are quoted verbatim with attribution; signals without an official rule are labelled analyzer extensions.
* NFR-006: Data protection.
  * Objective threshold or evaluation condition: secret headers and fields masked; body, query, path-parameter and SQL values kept only as field paths or URL templates plus keyed hashes (per-run key never written) unless body capture is explicitly enabled; header values kept in clear only for a short list (`content-type`, `content-length`, `content-encoding`, `cache-control`, `accept-encoding`) and hashed otherwise; synthetic data in fixtures, demo and CI; raw recordings and traces deleted when a run succeeds, kept after a failure or an interruption only for `--resume` and deleted when the next run starts without resuming them or on `greenapi clean`, unless kept explicitly, and never uploaded by CI templates.
* NFR-007: Safe outgoing calls.
  * Objective threshold or evaluation condition: every call that `greenapi` makes or forwards (endpoints stage target and specification URLs, record egress to real dependencies, replay, remote Arazzo or OpenAPI sources) targets a host in `safety.allow_hosts`; non-idempotent methods to any host other than the run-scoped Microcks need `safety.allow_writes` and are never retried, an explicit `retry` on such a step being refused and reported; a dry-run lists planned calls.
* NFR-008: Local-only exposure.
  * Objective threshold or evaluation condition: the recorder, Microcks, the Collector and `greenapi serve` bind or publish on 127.0.0.1 by default; any other address needs an explicit option and prints a warning.
* NFR-009: Test coverage.
  * Objective threshold or evaluation condition: unit tests for every module, contract tests for every schema, an end-to-end test with containers (skipped without a runtime), an offline end-to-end run and a Windows run before release.
* NFR-010: Performance (planner-set targets).
  * Objective threshold or evaluation condition: each stage of the demo journey completes in 60 s or less, and `greenapi demo` completes in 5 min or less on an 8 GB laptop with prefetched images, excluding image pulls and the application build; the CI template completes in 10 min or less.
* NFR-011: Resource footprint (planner-set target).
  * Objective threshold or evaluation condition: Microcks, the Collector, the demo application and the tool together stay at or below 4 GB of memory during the demo run, measured in the spike and in rehearsal.
* NFR-012: Cross-platform.
  * Objective threshold or evaluation condition: `greenapi` runs on Windows 10 or 11 (PowerShell, Docker Desktop or Podman), macOS and Linux without Bash.
* NFR-013: Dashboard quality.
  * Objective threshold or evaluation condition: one self-contained file with no network dependency, French and English, keyboard navigable, no meaning conveyed by colour alone, printable.
* NFR-014: Supply-chain pinning.
  * Objective threshold or evaluation condition: container images pinned by digest, the OpenTelemetry agent pinned by checksum, and every version recorded in the run manifest.
* NFR-015: Live-demo robustness.
  * Objective threshold or evaluation condition: preflight before services start, a timeout per stage, teardown on failure or interruption, resume from any stage, one run at a time per port map.
* NFR-016: Configuration guardrails.
  * Objective threshold or evaluation condition: unknown keys are rejected with a suggestion; every default is documented; secrets come only from the environment and are redacted from the manifest; the documentation states that `greenapi.yaml` commands and plugins execute code and must be reviewed like code.
* NFR-017: Plugin API stability.
  * Objective threshold or evaluation condition: the plugin interfaces carry a version number; a plugin declaring another major version is refused with a clear message; a test plugin outside the package registers a signal detector and a stage without changing built-in code.

### Devoxx promise register

Each row is a promise from [docs/cfp/devoxx-france-2027.md](../../../docs/cfp/devoxx-france-2027.md), [docs/cfp/devoxx-france-2027.en.md](../../../docs/cfp/devoxx-france-2027.en.md) or the diagrams under [docs/cfp/diagrams](../../../docs/cfp/diagrams). C is the Conférence, T the Tools-in-Action, L the Hands-on Lab, N the common section 1 notes and wording rules, G the diagrams, S the section 6 pre-submission checklist. P12-T03 turns this table into the machine-checked register and attaches a verification to each row.

Spike-gated set, whose status P01-T02 decides: PRM-08 (server-side evidence of uncompressed and uncached exchanges), PRM-09, PRM-23 (memory and platforms) and PRM-30. Conditional promise: PRM-27, `verified` through P14 when Microcks 2.0 ships, otherwise `not-applicable` with the reason `microcks-2-not-released`, the Microcks 1.16 path being verified by the demo itself.

| ID | Promise | Formats | Requirements | Owning tasks |
|----|---------|---------|--------------|--------------|
| PRM-01 | The completed business journey is the unit of measure | C, T, L, N | FR-012 | P06-T01, P09-T01 |
| PRM-02 | No code change in observed services: base URLs and a JVM agent flag | C, T, G | NFR-001, FR-024 | P04-T05, P10-T04, P11-T01 |
| PRM-03 | A recording proxy captures external and internal calls, their size and the fields read, keeping only structure and hashed values (by default, and always in the demo) | C, T, G | FR-005, NFR-006 | P04-T02, P04-T06, P11-T03 |
| PRM-04 | OpenTelemetry Java agent, local Collector, OTLP JSON files, internal call tree, no tracing backend | C, T, L, G | FR-004, FR-007 | P04-T01, P04-T04 |
| PRM-05 | Microcks replaces the dependencies | C, T, L | FR-008 | P04-T03 |
| PRM-06 | Arazzo workflows generated from recorded traffic, data dependencies as runtime expressions | C, T, L | FR-010 | P05-T02 |
| PRM-07 | Built-in Arazzo runner, one `traceparent` per step | C, L, G | FR-011 | P05-T03 |
| PRM-08 | Signals: N+1, duplicate calls, over-fetching, polling, parallelisable sequential calls, uncompressed or uncached exchanges | C, T, L | FR-013 | P06-T02, P11-T01 |
| PRM-09 | SQL N+1 from traces only if the spike confirms database spans, otherwise Creedengo GCI72 | C, T, L, N | FR-013 | P01-T01, P06-T02 |
| PRM-10 | Signals linked to official APIGreenScore rules when one exists, verbatim titles, extensions labelled | C, T, L, N | NFR-005 | P06-T02, P09-T01, P12-T02 |
| PRM-11 | Calls, bytes and milliseconds first, then energy and CO₂e as a range with the method shown | C, T, G | FR-014, NFR-004 | P06-T03, P09-T01 |
| PRM-12 | Optimised contract served by Microcks as a distinct version, optimised plan replayed, before and after deltas, before any code change | C, T, L, G | FR-016 | P07-T01, P07-T02, P07-T03 |
| PRM-13 | Simulation compared with reality after the fix | L | FR-017 | P07-T04, P09-T03 |
| PRM-14 | A journey budget blocks regressions in CI; the pull request fails, then passes | C, T, L, G | FR-018, FR-027 | P08-T01, P08-T03, P11-T04 |
| PRM-15 | The journey budget is documented by an ADR `journey_budget` | C, L | FR-018 | P08-T02 |
| PRM-16 | One command, one journey, one verdict | T, G | FR-001 | P02-T02, P10-T01 |
| PRM-17 | A journey report and dashboard: calls, bytes, latency, signals, rules, call tree | C, T, G | FR-019, FR-020 | P02-T04, P09-T01 |
| PRM-18 | Commands, CI workflow and a ready-to-clone repository; open-source tooling | C, T | FR-027, FR-031 | P03-T01, P03-T02, P08-T03, P12-T04 |
| PRM-19 | Live end-to-end demo on an insurance quote journey: orchestrator, pricing, customers and documents mocked by Microcks, local database | C, T, L, G | FR-025 | P11-T01, P11-T02 |
| PRM-20 | Timed demo with resume points and pre-generated fallback reports labelled on screen | C, T | FR-026, FR-020 | P11-T03, P09-T01 |
| PRM-21 | Each Lab step has a checkpoint and a solution branch | L | FR-030 | P13-T01, P13-T03 |
| PRM-22 | Environment check script for the Lab | L | FR-022 | P10-T02, P13-T01 |
| PRM-23 | Lab offline after prefetch; Docker or Podman; 8 GB target; Python 3.10+; JDK and Maven or a containerised build | L | FR-023, NFR-011, NFR-012 | P01-T01, P10-T03, P12-T01, P13-T01 |
| PRM-24 | Participants implement batch call, field filtering, cache and event instead of polling; the polling signal disappears | L | FR-025, FR-011 | P05-T03, P11-T02, P13-T03 |
| PRM-25 | A pipeline reusable on one's own APIs, plugged into an existing service without touching its code | T, L | FR-002, FR-024 | P02-T03, P10-T04, P13-T04 |
| PRM-26 | Lab in 3 h with a 2 h variant | L | FR-030 | P13-T02, P13-T04 |
| PRM-27 | Microcks 2.0 session shown if released before the event, otherwise everything on Microcks 1.16 | C | FR-032, NFR-014 | P01-T02, P14-T01, P14-T02 |
| PRM-28 | Every promise tracked in a coverage matrix checked by script before the event | N | FR-029 | P12-T03 |
| PRM-29 | Demo of the journey extension ready by mid-March 2027 | N | Phase Checklist milestone | P11-T05, P12-T04 |
| PRM-30 | Microcks call counters cross-check the observed calls | G, S | FR-008, FR-012 | P01-T01, P04-T03, P06-T01 |
| PRM-31 | 100 % local and replayable in CI | G | NFR-008, FR-027 | P04-T01, P08-T03, P12-T01 |
| PRM-32 | Every endpoint is green, the journey is not | C, G | FR-021, FR-025 | P06-T04, P09-T01, P11-T01, P12-T01 |
| PRM-33 | Nothing from the 2026 talk is replayed | T, N | FR-026 | P11-T03 |
| PRM-34 | One arc: record, mock, model, replay, analyse, simulate, gate | C, T, L, G | FR-001, FR-003 | P02-T02, P11-T03 |
| PRM-35 | The completed-journey unit follows Green Software Foundation guidance that is still a draft, not endorsed | C, N | NFR-004 | P06-T03, P09-T01, P12-T02 |
| PRM-36 | With the optimised contract, the budget is respected (projected from the simulation) | G | FR-016, FR-018 | P08-T01, P09-T01 |

## Risks and Open Questions

| Priority | Type | Risk, question, or planning item | Affected work | Impact | Smallest action or evidence needed | Owner |
|----------|------|----------------------------------|---------------|--------|------------------------------------|-------|
| H | risk | Scope versus calendar: 52 tasks, about 102 person-days (75 on the demo-critical path before mid-March), for two speakers who also prepare the talks; capacity confirmed at about 3.5 days per week each (D10) | Plan-wide | Demo not ready by mid-March (PRM-29) | Protect the demo-critical path, apply the cut lines in order, end-of-February go or no-go with its criteria and no-go route | user |
| H | risk | The spike must finish before 10 January 2027 to fix the CFP wording | P01, DGF-001 P02-T02 | Promises submitted unverified | Time-box P01 to 7 January 2027; submit with the fallback wording if an item is still open | user |
| M | open question | GitHub organisation, repository name and licence still to confirm with AXA France | P03-T01, PRM-18 | Tools-in-Action promise not deliverable | Ask AXA France now; P03 can start as soon as they answer | user |
| M | risk | Memory of Microcks, the Collector and Spring Boot on an 8 GB laptop | P01-T01, P11-T02, P13-T01 | Lab participants blocked | Measure in the spike against NFR-011; tune JVM flags; prebuilt image | downstream |
| M | risk | Microcks behaviour on example headers (`ETag`, `Cache-Control`) and compression is unverified | P01-T01, P06-T02 | Uncached and uncompressed signals not shown on mocks | Spike check; client-side evidence and local gzip estimate as fallback | downstream |
| M | risk | OpenTelemetry pieces are not stable: alpha `file` exporter, OTLP file format in Development, experimental header-capture variables | P04-T04, P11-T02 | Format drift breaks the importer or the demo | Pin versions (NFR-014); golden fixtures with stable and legacy names | downstream |
| M | risk | Value lineage can mislabel fields used inside the orchestrator as unused (over-fetching false positive) and create false data links in generated Arazzo | P05-T02, P06-T02 | Wrong findings on stage | Show the definition, confidence labels, minimum value length, golden tests | downstream |
| M | risk | Energy figures challenged as unscientific | P06-T03, P09-T01 | Credibility | Physical metrics first, disclosed coefficients and ranges, SCI framing, no double counting | downstream |
| M | risk | APIGreenScore licence (CC BY-NC-ND) versus quoting titles in an open-source tool | P06-T02, P12-T02, P03-T01 | Licence complaint | Quote titles only, unchanged, with attribution; confirm the reading with the API Thinking Collective or AXA legal (CFP checklist) | user |
| M | risk | Recordings and traces can contain personal data in an insurance context | P04-T02, P04-T04, P05-T02, P08-T03 | Data exposure | NFR-006 defaults: synthetic data, keyed hashes, no raw artefacts in CI, deletion at the end of a run | downstream |
| M | risk | Internal content leaks into the public repository | P03-T02 | Data and reputation exposure | Allow-list export, deny-list check, secrets scan, no internal history | downstream |
| M | risk | If the Lab is accepted, its guide and branches must be produced between the notification (expected around early February, unverified) and the event | P13-T02 to P13-T04 | Late Lab material | Shared kit built early (D6); reuse the demo variants | user |
| M | risk | Two plans describe the tool (DGF-001 and this one) | Plan-wide | Implementer follows the superseded plan | Follow-up item: add a pointer in DGF-001 | user |
| L | risk | The event-stream wait is a non-standard Arazzo extension | P05-T03, P13-T03 | Confusion on stage | Label it as an analyzer extension in the Arazzo reference page | downstream |
| L | risk | Microcks 2.0 Arazzo support may not be usable before the event | P14 | P1 adapter slips | P14 stays behind its external condition; P0 does not depend on it | user |
| L | risk | Spectral may not recognise Arazzo 1.1.0 (unverified, research W10) | P05-T04 | Lint notice only | Emit 1.0.1; "not linted" notice | downstream |
| M | open question | Database span attribute names and the Java agent's JDBC capture are not covered by the research | P01-T01, P04-T04, P06-T02 | SQL N+1 promise (PRM-09) unproven | Record them from the spike output; Creedengo GCI72 fallback | downstream |

## Dependencies

* Docker or Podman on demo, CI and Lab machines: runs Microcks and the Collector.
* JDK 17 and Maven on preparation machines (or the containerised build): builds the demo application; Lab machines can use the prebuilt image instead.
* Microcks Uber `quay.io/microcks/microcks-uber:1.16.0-native`, an OpenTelemetry Collector image with the `file` exporter and the OpenTelemetry Java agent: pinned in P01.
* AXA France approval, organisation, repository name and licence for the public repository (D5).
* A GitHub organisation where the speakers can create the repository, enable secret scanning and run Actions.
* Outside testers for the Lab dry run (P13-T04).
* DGF-001 P02 (CFP track) consumes the P01-T02 wording deltas before 10 January 2027.

## Sources

* [docs/cfp/devoxx-france-2027.md](../../../docs/cfp/devoxx-france-2027.md): the three proposals, wording rules, committee notes, pre-submission checklist.
* [docs/cfp/devoxx-france-2027.en.md](../../../docs/cfp/devoxx-france-2027.en.md): English adaptation of the Conférence.
* [docs/cfp/diagrams](../../../docs/cfp/diagrams): promised pipeline, architecture and "endpoints green, journey not" narrative.
* [.copilot-tracking/research/2026-12-06/devoxx-green-api-flows-research.md](../../research/2026-12-06/devoxx-green-api-flows-research.md): evidence C1 to C19 and W1 to W29.
* [.copilot-tracking/plans/2026-12-06/devoxx-green-api-flows-plan.md](../2026-12-06/devoxx-green-api-flows-plan.md): earlier tool design, confirmed decisions and 51 critique dispositions reused here.
* [.copilot-tracking/reviews/plans/2026-12-16/devoxx-green-journey-tool-plan-critique.md](../../reviews/plans/2026-12-16/devoxx-green-journey-tool-plan-critique.md): the independent critique of this plan and its 65 findings.
* [scripts/green-api-auto-discover.py](../../../scripts/green-api-auto-discover.py), [scripts/adr_rules.py](../../../scripts/adr_rules.py), [scripts/generate-dashboard.py](../../../scripts/generate-dashboard.py), [scripts/greenapianalyzer-server.py](../../../scripts/greenapianalyzer-server.py), [dashboard/index.html](../../../dashboard/index.html): re-read on 2026-12-16 for the endpoints stage, the ADR checker, the dashboard and `serve`.
* `git remote -v`, `git ls-files reports` and [.gitignore](../../../.gitignore): internal hosting and tracked internal reports behind D5.
* Business sources: quick search for `.adr-config.yml` and Markdown front matter with `brd_id` or `prd_id` (terms: journey, parcours, greenapi, Microcks, Arazzo); none found in the repository; `templates/adr/` holds templates, not project decisions.

## Critique Disposition

* Critique setting and provenance: standard; default (no user direction to skip or deepen)
* Critique status: Complete
* Latest critique and verdict: [.copilot-tracking/reviews/plans/2026-12-16/devoxx-green-journey-tool-plan-critique.md](../../reviews/plans/2026-12-16/devoxx-green-journey-tool-plan-critique.md) with verdict Revise (1 Critical, 15 High, 42 Medium, 7 Low)
* Earlier critiques: none for this plan
* Limitations: lens reasoning effort used the host default; no runtime execution
* Scope note: corrections for Critical and High findings changed requirements and scope: NFR-006 and NFR-007 rewritten (data minimisation, raw-data lifecycle, one rule for every outgoing call), FR-015 reworded (ADR template where one applies), five promises added (PRM-32 to PRM-36), a release candidate added before `v1.0.0`, and D10 answered; the user may ask for a follow-up critique of these changes.

| Critique run and finding | Disposition | Action owner | Exact resolving evidence | Decision route | Plan response or residual risk |
|--------------------------|-------------|--------------|--------------------------|----------------|--------------------------------|
| PC-001 [Critical] Launcher and package share the name greenapi | resolved | planning parent | P02-T01 names greenapi.sh and greenapi.cmd; greenapi stays the package and console script | direct planner correction | Launchers renamed |
| PC-002 [High] The bearer token cannot reach the unchanged analyzer through the environment | resolved | planning parent | P06-T04 bootstrap reads the token inside the child (runpy), allow-listed hosts only, sys.orig_argv test; analyzer unchanged | direct planner correction | Token never on a command line; D2 honoured |
| PC-003 [High] The endpoints stage and the goldens can trigger Spectral installs | resolved | planning parent | P06-T04 passes --skip-spectral unless spectral is on PATH, with a stubbed npx/npm test; P02-T05 goldens use --skip-spectral --skip-dashboard | direct planner correction | No install path; offline-safe |
| PC-004 [High] The host allow-list guards replay only | resolved | planning parent | NFR-007 covers every call greenapi makes or forwards; P04-T02 real-mode egress rule and refusal test; P06-T04 allow-listed target; P05-T01 remote sources; P10-T04 init writes mock mode | direct planner correction | One shared host and write rule |
| PC-005 [High] The default write rule refuses the demo journey | resolved | planning parent | P05-T03 always allows the run-scoped Microcks; P10-T01 demo and lab profiles allow writes (loopback, synthetic) with a POST replay test | direct planner correction | Demo runs without configuration |
| PC-006 [High] A journey with zero observed calls can pass the gate | resolved | planning parent | P06-T01 defines completed and failed (no observation); P08-T01 fails the verdict (exit 3, or 4 in strict mode) with a test | direct planner correction | Empty observations cannot pass |
| PC-007 [High] not_verified has no state in the ADR model | resolved | planning parent | P08-T02 reuses the skipped state for all-unverifiable ADRs, verifiable checks decide ok, additive verified field and journeys argument, season-1 exit-0 test; changes list updated | direct planner correction | Season-1 gate and score unaffected |
| PC-008 [High] The agent jar and images come from a task that is neither a dependency nor protected | resolved | planning parent | P04-T01 artefact cache; P04-T05 uses it; P10-T03 builds a manifest that P11-T02 and P13-T01 extend; P10-T03 on the protected path; January milestone names the P11-T01 orchestrator with the P01 toy as fallback | direct planner correction | January milestone and offline path consistent |
| PC-009 [High] P04-T05 depends on P10-T01, which depends back on it | resolved | planning parent | P04-T05 wiring callable by any stage, tested with a fake target; once-per-run start stays in P10-T01 | direct planner correction | Loop removed |
| PC-010 [High] Plan B fallback runs have no producer and can be pruned | resolved | planning parent | P11-T03 greenapi demo --make-fallback into samples/journey-demo/fallback/ (committed, synthetic); P09-T03 never prunes fallback runs; bundle manifest entry | direct planner correction | Plan B has a producer and a home |
| PC-011 [High] Resume needs recordings that the run contract deletes | resolved | planning parent | P02-T04 run-folder lifecycle; NFR-006 deletion rule; P10-T01 resume reuses kept raw data and re-records from record; demo and lab keep recordings | direct planner correction | Resume works without lingering data |
| PC-012 [High] The release gate contradicts the calendar and lacks evidence | resolved | planning parent | P12-T04 rc1 by 15 March and v1.0.0 between 22 March and 2 April with offline, Windows, rehearsal, CI-pair and Lab evidence; skipped is not passed; P12-T03 exit codes; dependencies add P11-T04, P11-T05 and the Lab tasks | direct planner correction | Gate consistent with the calendar |
| PC-013 [High] doctor --lab is on the protected path but depends on conditional Lab work | resolved | planning parent | P10-T02 keeps generic checks in a registry; P13-T01 registers the --lab checks and adds the git bundle and Maven repository through the P10-T03 manifest | direct planner correction | Protected path no longer depends on Lab work |
| PC-014 [High] The containerised demo has no networking design and no image source | resolved | planning parent | P01-T01 containerised-orchestrator item per runtime; P11-T02 image build, registry, digest, networking from the spike, JDK and Maven fallback | direct planner correction | No-JDK Lab path designed and tested |
| PC-015 [High] FR-015 has no ADR template for three signal kinds | resolved | planning parent | P07-T01 binding template mapping per signal kind, new 0012 batch-calls template (narrative) with README row and test; P08-T02 adds its journey_budget check; FR-015 reworded to where one applies | direct planner correction | Every recommendation carries the right ADR or a stated none |
| PC-016 [High] Two promised signals have no fixed variant, so the disappearance check cannot pass | resolved | planning parent | P11-T02 adds the concurrent-calls variant and the batched-query variant (gated on PRM-09) | direct planner correction | Every promised signal has a fix to show |
| PC-017 [Medium] The projected budget verdict shown by diagrams 2 and 3 has no task | resolved | planning parent | P08-T01 projected budget on the after-state, labelled, no exit-code effect; contract field; P09-T01 view; PRM-36 row added in the register group | direct planner correction | Diagram promise implemented honestly; CFP rewording as follow-up |
| PC-018 [Medium] The register omits three promises | resolved | planning parent | Register rows PRM-32 (endpoints green, journey not), PRM-33 (nothing from 2026 replayed), PRM-34 (seven-step arc) with owners; P11-T03 shows season-1 as one panel | direct planner correction | Promises checked before the event |
| PC-019 [Medium] The GSF draft qualifier has no task | resolved | planning parent | P06-T03 methodology bullet, P09-T01 methodology view and P12-T02 methodology page carry the GSF draft qualifier; PRM-35 added in the register group | direct planner correction | Wording rule honoured |
| PC-020 [Medium] The Executive Summary claims a verification per promise | resolved | planning parent | Executive Summary says 36 promises traced to requirements and owning tasks, verifications attached by P12-T03 | direct planner correction | Claim matches the register |
| PC-021 [Medium] The Lab demo cut has no requirement | resolved | planning parent | P11-T03 --cut lab bullet (six steps, 3 h and 2 h); In Scope lists the Lab cut | direct planner correction | Lab cut checkable |
| PC-022 [Medium] Several tasks name no test, and the completion rule is vacuous for P01 | resolved | planning parent | Tests named in P03-T02, P05-T04, P10-T03, P11-T03, P12-T03, P02-T03 (schema contract), P09-T02 (NFR-013 checks); completion evidence covers P01 spike results | direct planner correction | Every control has a test |
| PC-023 [Medium] Time and memory budgets are first measured in March | resolved | planning parent | P01-T01 timing item against NFR-010; P08-T03 hard timeout and duration check; P11-T05 total duration and peak memory | direct planner correction | Budgets measured from the spike onward |
| PC-024 [Medium] The spike-gated promise set is defined three ways | resolved | planning parent | One spike-gated set above the register (PRM-08 server-side part, PRM-09, PRM-23, PRM-30) and conditional PRM-27, cited by P01-T01, P01-T02 and P12-T03 | direct planner correction | Single source for the spike gate |
| PC-025 [Medium] The live CI pair is unprotected and P11-T05 misses prerequisites | resolved | planning parent | P11-T04 and P03 on the protected path; fallback to labelled recorded ci runs if the repository is not approved by 1 March 2027, PRM-18 escalated to the user; P11-T05 depends on P10-T02 and P10-T03 | direct planner correction | CI pair protected with a fallback |
| PC-026 [Medium] Cuts and not-applicable statuses need closed reasons and user approval | resolved | planning parent | P12-T03 closed reasons and recorded user approval for not-applicable, printed in release mode; cut-line recording added in the calendar group | direct planner correction | Honesty gate not bypassable |
| PC-027 [Medium] Database span attributes and JDBC capture are unsourced | resolved | planning parent | P04-T04 records database attribute names and JDBC capture from the spike output; risk row added; PRM-09 stays spike-gated | direct planner correction | Unsourced premise made explicit |
| PC-028 [Medium] Official texts in binding places are unverified | resolved | planning parent | P06-T02 copies the compression title from the official README before use and labels the signal an extension until then; P12-T02 checks each disclosed label against the official grid | direct planner correction | Verbatim rule protected |
| PC-029 [Medium] Coefficient bounds and the decimal-GB convention rest on unread sources | resolved | planning parent | P06-T03 reads each coefficient source and unit before P02-T04 fixes defaults, or records the assumption and its effect | direct planner correction | Figures defensible on stage |
| PC-030 [Medium] The cited i18n test precedent requires Node.js | resolved | planning parent | P09-T02 tests are pure Python; the Node-based script is cited as a pattern only | direct planner correction | No undeclared Node dependency |
| PC-031 [Medium] Data minimisation falls short of PRM-03 | resolved | planning parent | NFR-006 hashes path parameters and non-listed header values; P02-T03 secret_headers and secret_fields; P04-T02 masking; PRM-03 qualified; P11-T03 demo mocks from OpenAPI examples with body capture off | direct planner correction | Promise true on stage |
| PC-032 [Medium] Collector image, secrets scanner and Spectral version are not named or pinned | resolved | planning parent | P01-T02 names and pins the Collector distribution, the secrets-scanner image, the exact Spectral version and the agent | direct planner correction | All pins named |
| PC-033 [Medium] The endpoint gate cannot fire by default and its exit mapping is incomplete | resolved | planning parent | P02-T03 endpoints.min_score; P06-T04 gate outcome 1, exit 5 or 6 for analyzer runs without a report, ADR outcome through P08-T02; P02-T02 exit-code line updated | direct planner correction | Endpoint gate configurable and mapped |
| PC-034 [Medium] Egress routing to mocks happens after record, and manual is undefined in non-interactive runs | resolved | planning parent | P04-T03 binds egress routes at recorder start and keeps mock as verification; P04-T06 manual exits 5 in non-interactive runs; P10-T01 setup starts the recorder | direct planner correction | Record reaches mocks; CI never waits |
| PC-035 [Medium] Dependency lists omit prerequisites the text needs | resolved | planning parent | Edges added: P02-T04, P04-T06, P08-T01, P09-T01, P10-T01, P11-T02, P11-T05, P08 and P11 and P13 phase lines; script check: 52 tasks, no cycle, path closed | direct planner correction | Prerequisites explicit |
| PC-036 [Medium] The season-1 ADR golden reads the live templates folder | resolved | planning parent | P02-T05 ADR goldens on tests/fixtures/adr-season1/ and a named refresh command | direct planner correction | Goldens independent of new templates |
| PC-037 [Medium] Spike outputs are not ignored when the spike runs, and its machines are unnamed | resolved | planning parent | P01-T01 first step adds spikes/ to .gitignore and checks git status; machines and versions named | direct planner correction | No spike output can be committed |
| PC-038 [Medium] The calendar has no effort figures, capacity check or go/no-go criteria | resolved | planning parent; capacity: user | Calendar effort column, capacity statement, go/no-go criteria and no-go route, cut order by protected-path savings, both speakers rehearse every cut (P11-T05); D10 answered 2026-12-16: about 3.5 days per week per speaker | significant user decision (capacity) | Accepted residual: estimates are rough; the end-of-February checkpoint is the control |
| PC-039 [Medium] Installed and packaged modes cannot find their resources | resolved | planning parent | P02-T01 package data, packaged season-1 copy with locator and equality test, installed-wheel test; P12-T04 image entrypoint | direct planner correction | Installed, clone and image modes defined |
| PC-040 [Medium] Timing-based budget rules can flip in CI and the Lab | resolved | planning parent | P08-T01 timing rules advisory in ci and lab unless enforce_timing; P08-T03 timeout and image cache | direct planner correction | Deterministic live gate |
| PC-041 [Medium] The memory budget has no control | resolved | planning parent | P04-T01 per-service memory limits; P10-T02 container-runtime memory check; P11-T02 heap and limits within NFR-011 | direct planner correction | Memory budget controlled |
| PC-042 [Medium] Golden byte counts are exact while compressed sizes vary | resolved | planning parent | P11-T02 goldens and P12-T01 assert exact calls and decoded bytes, compressed wire bytes within 1 percent, pinned JDK | direct planner correction | No false Windows failures |
| PC-043 [Medium] "Each endpoint scores green" is undefined and unchecked | resolved | planning parent | P06-T04 defines green from the total and green_score.endpoint_rules and shows it; P12-T01 asserts it on baseline and fixed runs | direct planner correction | Central contrast verified |
| PC-044 [Medium] Lab checkpoint 5 and the CI pair depend on public GitHub state | resolved | planning parent | P13-T01 checkpoint 5 is two local ci-profile runs (exit 3 then 0); P03-T02 maps publish/github/workflows/ into .github/workflows/ and pushes the CI demo and lab branches | direct planner correction | Offline-verifiable checkpoint; public CI wired |
| PC-045 [Medium] The Microcks run delta includes endpoints-stage calls | resolved | planning parent | P04-T03 snapshots per recording session | direct planner correction | Endpoints-stage calls excluded |
| PC-046 [Medium] The season-1 analyzer sends the token over unverified TLS | resolved | planning parent | P06-T04 sends a token only to allow-listed hosts; P12-T02 discloses the season-1 TLS behaviour | direct planner correction | Accepted residual: season-1 TLS stays unverified (NFR-003) |
| PC-047 [Medium] Reuse, residue and writes on a named Microcks instance are undefined | resolved | planning parent | P04-T03 named-instance rule: explicit option, content-hash reuse, removal with residue listed, partial on failure; P02-T03 allow_import_on_named | direct planner correction | Shared instances protected |
| PC-048 [Medium] An explicit retry on a non-idempotent step can duplicate writes | resolved | planning parent | NFR-007 and P05-T03 refuse an explicit retry on a non-idempotent step with a reported reason | direct planner correction | No duplicated writes |
| PC-049 [Medium] The export names no documentation pages and does not deny internal documents | resolved | planning parent | P03-T02 names docs/greenapi/ and docs/international/greenapi/ and denies docs/cfp/, the AXA Summit material and the season-1 promise matrices; P12-T02 uses the dedicated folders | direct planner correction | Banner part rejected: AXA authorship is public |
| PC-050 [Medium] The public push and the spike page lack an approval step | resolved | planning parent | P03-T02 push needs --confirm and a recorded dry-run approval; P01-T02 attaches the spike page only after AXA France validation | direct planner correction | No unapproved publication |
| PC-051 [Medium] Configuration commands, plugins and remote sources run without a trust model | resolved | planning parent | NFR-016 states configuration and plugins are code; P05-T01 allow-listed remote sources; P08-T03 pull_request only, no secrets for forks | direct planner correction | Trust model stated |
| PC-052 [Medium] The carbon-intensity default may not be redistributable | resolved | planning parent | P02-T04 requires a redistributable carbon-intensity source or no default, with a cited value in the demo configuration | direct planner correction | No licence breach in the public export |
| PC-053 [Medium] No licence gate before the first public push and the tag | resolved | planning parent | P03-T01 interim rule covers exported code; P03-T02 licence gate before the first push and each tag; P12-T04 tags pass through it | direct planner correction | Publication waits for the licence reading |
| PC-054 [Medium] The Lab schedule rests on an unsourced date and has no cut once accepted | resolved | planning parent | P13-T02 runs from the acceptance notice for four weeks, by 26 March 2027; early February recorded as a user-owned assumption; step 6 take-home cut; calendar row | direct planner correction | Lab material dated |
| PC-055 [Medium] The regression gate fails open in CI without a baseline | resolved | planning parent | P08-T01 strict mode treats a missing baseline as partial (exit 4) unless ci.allow_no_baseline; committed baseline by default; P02-T03 key | direct planner correction | Regression gate fails closed |
| PC-056 [Medium] A stale lock after a crash blocks the next run | resolved | planning parent | P10-T01 lock with process id and start time, reclaimed when stale; P11-T05 kill-during-run drill | direct planner correction | Restart after a crash |
| PC-057 [Medium] Public docs do not warn that the season-1 analyzer sends writes by default | resolved | planning parent | P12-T02 warns about the season-1 --methods default and recommends --methods get | direct planner correction | Users warned; default unchanged (NFR-003) |
| PC-058 [Medium] The release image builds from an unpinned base | resolved | planning parent | P12-T04 pins the base image by digest and Spectral exactly, runs season-1 goldens in the image, actions pinned by full SHA | direct planner correction | Reproducible release image |
| PC-059 [Low] The runtime detection order is the reverse of the cited script | resolved | planning parent | P04-T01 says Podman, then Docker, as the script does | direct planner correction | Citation corrected |
| PC-060 [Low] Register citations and format tags disagree with the tasks | resolved | planning parent | PRM-07 adds L, PRM-09 is C, T, L, N, PRM-25 adds T, PRM-30 is G and S; P02-T02, P09-T01, P10-T04 and P11-T01 cite the promises assigned to them | direct planner correction | Register and tasks agree |
| PC-061 [Low] FR-003 counts seven stages; the contract has eight | resolved | planning parent | FR-003 says the endpoints stage then the seven journey stages | direct planner correction | Count corrected |
| PC-062 [Low] P04-T01 forbids what NFR-008 allows | resolved | planning parent | P04-T01 publishes on 127.0.0.1 by default (NFR-008) | direct planner correction | Consistent with NFR-008 |
| PC-063 [Low] The 2 h Lab variant is never dry-run | resolved | planning parent | P13-T04 dry run also times the 2 h cut points | direct planner correction | Both variants rehearsed |
| PC-064 [Low] --lang and plugins list lack defined behaviour | resolved | planning parent | P02-T02 bullets for --lang and plugins list | direct planner correction | Behaviour defined |
| PC-065 [Low] Citation errors | resolved | planning parent | Corrected: P04-T03 metrics prefix, P01-T01 NFR-001, P07-T04 Lab checkpoint, What You May Not Know default wording, D4 source, P11-T01 diagram 1 scope and illustrative paths, P12-T02 W15 and D5, Spectral risk row | direct planner correction | Citations match their sources |

## Artifact Self-Check

* [x] Executive Summary, What You May Not Know, and the Phase Checklist come first and are understandable without reading the supporting sections.
* [x] Confirmed direction, grouped decisions, readiness, goals, scope, requirements, risks, and dependencies are current and consistent with the Phase Checklist.
* [x] Planning decision participation and provenance are recorded; D1 to D5 have persisted answers; D6 to D9 are planner proposals with rationale.
* [x] Functional and non-functional requirements are current, and every `FR-nnn` and `NFR-nnn` is cited by at least one task's Requirements (script check: 50 of 50).
* [x] Every `Pxx` has Goals, Dependencies, and a `Changes in the map:` line that matches the tags naming it. Every `Pxx-Txx` has Goals, Requirements, Details, References, and Dependencies (script check: 52 of 52).
* [x] Task Goals describe observable behaviour; contracts are marked binding (CLI, plugin API, configuration keys, run folder, journeys report, anchor mapping, profile names); other examples are illustrative.
* [x] Open decisions, risks, and questions live in their tables with the affected `Pxx-Txx` named.
* [x] Code, commands, and symbols use backticks. Existing files and folders are Markdown links that resolve from this plan file (script check: no broken link).
* [x] The change map answers one question with 11 parts and 3 boxes (slightly above the guideline because the external Microcks and Collector containers are shown).
* [x] Every arrow has an active verb and points from the part that acts; no Before diagram because no connection is removed or replaced.
* [x] Every new or changed part has its border class, a bold name, one clause and a tag naming real phases; `accTitle` and `accDescr` present; no fills, fonts, init line, front matter, edge IDs, or backticks inside labels. Rendering in light and dark was not checked (CLI session, no preview).
* [x] Risks, open questions, blockers, and follow-up items have owners and next actions.
* [x] The critique ran on the implementation-ready plan and every `PC-xxx` has a disposition (65 of 65; script check: no row left open).
* [x] Readiness does not rely on a critique that returned no result.
* [x] Planning execution, readiness, continuation owner, gates, next action, and implementation paths are complete and consistent.
* [x] Follow-Up Items remain outside active plan completion and acceptance claims.
* [x] Dependency graph checked by script: 52 tasks, no cycle, no unknown task reference; demo-critical path closed under its dependencies.
* Checked sections: all sections
* Missing or limited sections: diagram rendering not previewed (CLI session); effort figures are rough planner estimates

## Follow-Up Items

* Add a "superseded by GJA-001" pointer to the tool phases (P01, P03 to P09) of [.copilot-tracking/plans/2026-12-06/devoxx-green-api-flows-plan.md](../2026-12-06/devoxx-green-api-flows-plan.md): outside scope because it edits another plan; owner: user; next action: approve, then a one-line note.
* The end of [docs/cfp/devoxx-france-2027.md](../../../docs/cfp/devoxx-france-2027.md) carries a stray 2 h table that contradicts the main Lab table (a 10 min break in the 2 h variant): CFP track; owner: DGF-001 P02-T02.
* Diagram 2 labels the Simulate step "Microcks v2", which can read as Microcks 2.0 while it means the optimised contract version: CFP track; owner: DGF-001 P02-T02.
* The season-1 analyzer's `--methods` help text says `get` while the default is all methods: pre-existing defect outside this plan; owner: maintainers; next action: separate fix.
* The season-1 CI template reads `total_score` or `score`, which the report does not contain (research C12): pre-existing defect; owner: maintainers.
* Run the analyzer Docker image as a non-root user: pre-existing design; owner: maintainers.
* Redocly Respect adapter for Arazzo documents outside the runner's subset (DGF-001 D4): owner: maintainers; next action: plan when a user document needs it.
* Classify the base64-encoded default value in [scripts/sobriit_sender.py](../../../scripts/sobriit_sender.py) (raised by the critique, PC rejection note): outside scope because the file is never exported; owner: maintainers; next action: if it is a live credential, rotate it and remove the fallback.
* CFP wording updates for the CFP track (DGF-001 P02-T02): diagram 2 says "PR acceptée" after a simulated correction (the PR passes only after the real fix); the Conférence still says the Spring Boot stack is "à confirmer" (now confirmed by D4); the Lab's "8 Go visés" waits for the P01-T01 memory measure; the novelty claim is re-checked the week of submission.

## Handoff

* Authoritative implementation handoff: Planning Readiness and Next Step
