<!-- markdownlint-disable-file -->
# Changes record: GJA-001 devoxx-green-journey-tool

* Plan: [devoxx-green-journey-tool-plan.md](../../../devoxx-green-journey-tool-plan.md) (GJA-001, plan date 2026-12-16).
* Implementation: 2026-12-18, branch `claude/inspiring-pasteur-05ks3t`.
* Reused: the season-1 analyzer, dashboard template, ADR rules and templates of `thiernodialloAFA/axa-apigreenscoreanalyzer` at commit `7c7adda7`, copied unchanged where D2 and D3 require it.
* This folder is on the export deny-list: nothing here reaches the public repository.

## Summary

`greenapi` is one command line (Python standard library and PyYAML) configured by one `greenapi.yaml`. It runs `endpoints > record > mock > model > replay > analyze > simulate > gate` and then the report. Around it are the Spring Boot demo and its Python twin, the talks' cuts, the CI template, the `journey_budget` ADR checker, the bilingual dashboard with run history, the offline bundle, the Lab checks, the documentation in French and English, the promise register and its checker, and the allow-listed public export.

Everything here was tested offline: Microcks, the container runtime, the target and the collector are in-process fakes, and the Spring Boot orchestrator ran as a real JVM. Nothing ran against real containers: this machine has the Docker CLI but no daemon. The P01 spike, which owns those checks, is still to do.

## Status per task

Legend: **done**, its checks pass here; **done offline**, implemented and tested with fakes, and the real-machine check still belongs to P01 or P12-T01; **partial**, part of the task waits on the stated item; **not done**, with the reason.

| Task | Status | Evidence here | Waiting on |
|---|---|---|---|
| P01-T01 spike | not done | | Windows, Docker Desktop and Podman machines, real Microcks and Collector |
| P01-T02 pinned versions, spike evidence | partial | `greenapi/resources/versions.lock.json`: image digests, agent checksum and action SHAs read from the registries and release pages on 2026-12-18, each `verified_by_spike: false` | the spike evidence |
| P02-T01 package, launchers, harness | done | `test_cli`, `test_packaging` | |
| P02-T02 CLI, pipeline, plugin API | done | `test_cli`, `test_pipeline`, `test_plugins` | |
| P02-T03 layered configuration | done | `test_config`, generated configuration reference | |
| P02-T04 run folder, manifest, report contracts | done | `test_run_store`, report schema tests | |
| P02-T05 season-1 baseline | done | `tests/goldens/season1`, `test_season1` | |
| P03-T01 public repository | not done | | AXA France's licence and organisation decision |
| P03-T02 export | done | `test_export` (exact dry-run list, deny paths and strings, planted secret, push gates, one commit per release) | licence gate, approval of the dry-run digest below |
| P04-T01 run-scoped containers | done offline | `test_containers` with a fake runtime | real Docker and Podman (P01) |
| P04-T02 recording proxy | done | `test_recorder` | |
| P04-T03 Microcks adapter | done offline | `test_microcks` with FakeMicrocks | real Microcks 1.16 (P01) |
| P04-T04 OTLP traces | done offline | `test_traces` on OTLP JSON fixtures | real Collector and Java agent (P01) |
| P04-T05 target wiring | done offline | `test_target` | the agent on a real JVM with a live Collector (P01) |
| P04-T06 record stage, traffic sources | done | `test_orchestration`, `test_sources` | |
| P05-T01 to P05-T04 Arazzo engine | done | `test_arazzo_*`; lint with Spectral is skipped when Spectral is missing (it is here) | |
| P06-T01 to P06-T04 analysis | done | `test_analysis`, `test_endpoints_stage` | SQL N+1 from database spans waits on the spike (PRM-09) |
| P07-T01 to P07-T04 simulation and compare | done offline | `test_simulation`, `test_serve` | the optimised contract on real Microcks (P01) |
| P08-T01 to P08-T03 gate, ADR, CI template | done offline | `test_gate`, `test_adr_journey_budget`, `test_ci_template` (the template's own scripts run with bash on the demo fixtures) | a real CI run (P11-T04) |
| P09-T01, P09-T03 dashboard, history | done | `test_dashboard`, `test_serve` | |
| P09-T02 bilingual, accessible, offline | partial | the automated checks pass | the manual screen-reader pass was not done |
| P10-T01 to P10-T04 orchestration, doctor, prefetch, init | done offline | `test_orchestration`, `test_doctor`, `test_prefetch`, `test_init` | image export and import with a real runtime (P01) |
| P11-T01 demo orchestrator, contracts | done | `test_demo_java` ran the conf cut on the built jar | |
| P11-T02 variants, driver, goldens, packaging | partial | golden Arazzo and counts in `test_pipeline_e2e` | the demo image was not built (no daemon) |
| P11-T03 cuts, resume points, fallbacks | partial | `test_demo` (every cut on the twin, interrupt then `--from`, fallback banner) | the fallback runs must be produced on a real machine |
| P11-T04 CI demo pull request pair | not done | | the public repository (P03-T01) |
| P11-T05 rehearsal kit | not done | cue sheets are generated (`greenapi demo --cut ... --cue-sheet`) | rehearsals with the speakers |
| P12-T01 end-to-end, offline, Windows, performance | partial | offline end-to-end on fakes (`test_pipeline_e2e`); public CI demo job written | real-container end-to-end, network-off run, Windows run, durations and peak memory |
| P12-T02 documentation | done | `test_docs`, `python -m greenapi.docgen --check` | |
| P12-T03 promise register | done | `test_promises`, checker runs below | statuses move to `verified` after the real-machine runs |
| P12-T04 release | not done | | P12-T01, P11-T04, P11-T05, P03-T01 |
| P13-T01 Lab kit | done offline | `test_lab` (`greenapi lab check 0` to `6`, `doctor --lab`) | a run on participant-like laptops |
| P13-T02 to P13-T04 guide, branches, testers | not done | | the Lab's acceptance and testers |
| P14-T01, P14-T02 Microcks 2.0 | not done | | Microcks 2.0 is not released |

## Commands run and their results

All commands ran on Linux with Python 3.13.18 (the project's virtual environment unless stated), PyYAML 6.0.3, pytest 9.1.1, OpenJDK 21 and Maven 3.9.11, without a container daemon.

| Command | Result |
|---|---|
| `python -m pytest -q` | 339 passed, 1 skipped, 1027 subtests passed in 81 s. The skip is the real-container test, which needs `GREENAPI_CONTAINER_TESTS=1` and a runtime. With the system interpreter: 338 passed, 2 skipped; the extra skip is the wheel test, because that interpreter loads Debian's patched setuptools (`install_layout` error), a fault of this machine. |
| `python -m greenapi.docgen --check` | exit 0: both configuration pages are current, every schema key is described |
| `python scripts/check-devoxx-promises.py` | exit 0: 36 promises, 0 drift (quotes found in the CFP texts and diagrams, artefacts and test ids exist) |
| `python scripts/check-devoxx-promises.py --write` | wrote `docs/devoxx/promises.md` (27 implemented, 9 planned) |
| `python scripts/check-devoxx-promises.py --release` | exit 1, as expected before the real-machine runs: every registered test passed; two commands exited 6 (no container runtime): `python -m greenapi --profile lab doctor --lab` (PRM-21) and `python -m greenapi --non-interactive demo --cut conf` (PRM-29); no promise is `verified` yet |
| `python scripts/export-public.py` (dry run of commit `f9f5d5e`) | exit 0: 253 files, no deny-list or secret-pattern hit, digest `85bc357d37cad70195d3dd2a4b11242aec3b8b15b4cb06354c46700d0ed9a3f9`. The commit that adds this record changes no exported file, and the digest is unchanged. |
| `mvn -q -f samples/journey-demo/orchestrator/pom.xml package` | built `quote-orchestrator.jar` with JDK 21 for release 17 (the jar is ignored by git) |
| every tracked and new Python file compiled by Python 3.11 | no error. There is no Python 3.10 interpreter here; a search found no library API newer than 3.10 (HAR timestamps are parsed after replacing `Z`, bundle members are read as streams) |

Earlier checkpoints of the same work: 261 passed and 2 skipped before commit `a2116d0`; each commit's own suite passed before it was pushed.

## Deviations and extensions

### Command line

The binding contract holds: command names, stage order, exit codes, and every global option before the command. These are extensions:

* Global options are also accepted after the command (`greenapi run --profile ci`, as the plan itself writes it in P08-T03 and in the go or no-go criterion). An option written after the command overrides the same option written before; `--set` values from both places all apply, the later last. `--resume` and `--baseline` are accepted after the stage commands.
* `--no-open`; `prefetch --include`, `--skip-images`, `--skip-wheels`; `init --dir`, `--force`; `clean --all-runs`; `serve --bind`, `--root`; `report --open`; `demo --make-fallback`, `--lab-duration`, `--twin`, `--cue-sheet`; `lab check --file`.
* The `lab` profile falls back to the bundled demo configuration like `demo`; `greenapi lab check` maps a missing run state to exit 5.
* `python -m greenapi.docgen --check | --write` generates the configuration reference from the schema.

### Behaviour and data

* `ci.strict` defaults to false; the `ci` profile sets it to true.
* The per-run HMAC key exists only in memory and is never written; values are kept as keyed hashes that cannot be compared across runs.
* `--set` and environment overrides keep the case of user map keys (`target.start.env.SERVER_PORT`, `budgets.getQuote`); schema keys stay lower case.
* The model stage copies a self-contained target description into the run folder and references it as `../contracts/<file>`, so run folders are portable and never reveal local paths; the demo's generated Arazzo is a golden file.
* The documents contract gained a second example selected by `?fields=`, and FakeMicrocks dispatches on path and query parameters like Microcks' URI_ELEMENTS.
* `greenapi demo --make-fallback` writes one fallback run per run of a cut (the failing run and the fixed run of the pair), not one per cut.
* The offline bundle saves images by image ID and restores them under `localhost/greenapi/<name>:<tag>-<digest12>`, because `docker save` and `load` lose RepoDigests; Docker and Podman image IDs are compared without the `sha256:` prefix, which is unverified across runtimes.

### Versions

* Spring Boot 3.5.16 instead of the 3.3.4 of the season-1 sample (3.3.x is out of open-source support); checked on Maven Central.
* The orchestrator was built and tested with JDK 21 targeting release 17; no JDK 17 here.
* The demo image's base digests were read from Docker Hub on 2026-12-18; the image itself was not built.
* Action SHAs were read from each release page on 2026-12-18: checkout v7.0.1, setup-python v7.1.0, setup-java v6.3.0, cache v6.1.0, upload-artifact v7.0.2.

### Sources and labels

* The Aslan et al. (2018) electricity-intensity paper could not be read (the publisher returned 403), so it is not cited; the network coefficient range comes from Sustainable Web Design v4 (0.059 kWh/GB) and v3 (0.81 kWh/GB).
* Demo carbon intensity: Ember, France, 2025, 41.224 gCO2e/kWh (range 40.337 to 78.553 over 2022 to 2025), CC BY 4.0. Whether Ember's figure is lifecycle or direct was not confirmed.
* The season-1 labels stay unchanged (D2) and are disclosed in the methodology pages: `DE01_compression` measures compression while the official DE01 is about the smallest format; `US07_rate_limit`, `LO01_observability` and `DE06_delta` use those IDs with other meanings; 206 and BIN01 have no official ID. Each label was checked against the official grid's README.
* A copied season-1 comment names `ESignPay` (`scripts/green-api-auto-discover.py`, line 87). It is kept unchanged (D2), and the file is exported. To review in P03-T01.
* The season-1 files keep their "Summit AXA 2026" labels (`dashboard/index.save.html`, `scripts/generate-dashboard.py`, `scripts/green-api-auto-discover.py`, `tests/goldens/season1/dashboard-index.md`) because D2 and D3 keep them unchanged. They are in the export: to review in P03-T01.

### Export and register

* The allow-list adds `tests/`, `setup.py`, `MANIFEST.in` and `.spectral-arazzo.yml` to the plan's list, so the public CI can run. `lab/` is deferred to P13-T03. `tests/greenapi/test_export.py` and `test_promises.py` are excluded because the scripts they test are internal.
* The CFP texts are at the repository root, not under `docs/cfp/`; the checker looks in `docs/cfp/`, `docs/cfp/diagrams/`, then the root.
* An export approval is a line naming the digest, who and when, like the register's `not-applicable` approvals.
* The spike-gated promises (PRM-08, PRM-09, PRM-23, PRM-27, PRM-30) stay `planned` until P01-T02, as do the promises that wait on other tasks: PRM-18, PRM-21, PRM-26 and PRM-29.

## Not done here, and why

* P01 (spike): it needs Windows, Docker Desktop and Podman machines and the real images.
* P03-T01 (licence and organisation): this is AXA France's decision. Until it is recorded, `export-public.py --push` refuses to run (`licence.confirmed: false`).
* P11-T04 (CI pull request pair): it needs the public repository.
* P11-T05 and P12-T04 (rehearsals, release): they need the speakers and the items above.
* P12-T01 real-machine runs: real containers, a network-off run after `prefetch`, Windows, and durations and peak memory against NFR-010 and NFR-011. The public CI demo job (`publish/github/workflows/greenapi-tests.yml`) has never run.
* P13-T02 to P13-T04: they wait on the Lab's acceptance and on testers.
* P14: Microcks 2.0 is not released.
* The manual screen-reader pass of P09-T02 was not done: there is no screen reader here. It is still owed, and the result goes in this record.
* Python 3.10 is unverified: the code compiles under 3.11 and uses no API newer than 3.10, and the public CI matrix includes 3.10.
* No fallback runs and no demo baseline report are committed. Producing them with fakes would give them false provenance, so they come from `greenapi demo --make-fallback` on a machine with a container runtime.

## Waiting for the user's approval

* The export dry run above (253 files). To approve it after reviewing the list printed by `python scripts/export-public.py`, add the line `Approved export digest <digest> by <who> on <YYYY-MM-DD>` to this record: `--push` accepts only that form, and a digest written anywhere else approves nothing. The push also stays refused until the licence reading is confirmed in `publish/manifest.yaml` (P03-T01).
* The licence reading of the APIGreenScore grid: the README badge says GPL v3, while LICENCE.md says CC BY-NC-ND 4.0. Until it is settled, only official titles are quoted.
* Any `not-applicable` entry in the register (reason and approval): none so far.

## Files

Since `793d69d`:

* Added: `greenapi/` (CLI, configuration, stages, observers, Arazzo engine, analysis, dashboard, run store, safety, prefetch, doctor, init, demo, Lab, docgen, schemas, versions lock); `samples/journey-demo/` (orchestrator, contracts, journey, twin, ADRs, cue sheets, golden); `templates/ci/greenapi-journeys.yml`; `templates/adr/` (including `0011-journey-budget.md` and `0012-batch-calls-us05.md`); `docs/greenapi/`, `docs/international/greenapi/`, `docs/devoxx/`; `publish/`; `scripts/check-devoxx-promises.py`, `scripts/export-public.py`; the season-1 scripts, dashboard template and Spectral rules; `tests/greenapi/`, `tests/goldens/`, `tests/fixtures/`.
* Modified: `README.md`, `.gitignore`, `pyproject.toml`, and the foundation modules and tests of the initial commit (`cli.py`, `config.py`, `pipeline.py`, `run_store.py`, the two schemas, `test_cli.py`, `test_config.py`).
* Removed: none.
