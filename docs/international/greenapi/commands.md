# Commands

[Version française](../../greenapi/commandes.md) · [Index](README.md)

`greenapi` is one command line, `python -m greenapi` from a checkout, with the launchers `greenapi.sh` and `greenapi.cmd`.

## Global options

These options go before or after the command name: `greenapi --profile ci run` and `greenapi run --profile ci` are the same. Written after the command, an option overrides the same option written before it, and `--set` values from both places all apply, the later last. `--only`, `--skip`, `--from` and `--to` are accepted after `run`, `--resume` and `--baseline` after `run` and the stage commands.

| Option | Effect |
|---|---|
| `--config FILE` | configuration file (default: `greenapi.yaml` in the current folder; the `demo` and `lab` profiles fall back to the bundled demo) |
| `--profile NAME` | `local`, `demo`, `ci` or `lab` (see [Profiles](profiles.md)) |
| `--set key=value` | overrides one configuration key, repeatable (`--set report.lang=en`) |
| `--run-dir DIR` | reports folder for this command (default: `report.dir`) |
| `--lang fr\|en` | language of the summary, the dashboard and the messages |
| `--json` | machine-readable output on stdout |
| `--verbose` | more detail on stderr |
| `--non-interactive` | never prompts nor pauses |
| `--no-open` | does not open the dashboard |
| `--only a,b` / `--skip a,b` | runs only, or skips, these stages |
| `--from STAGE` / `--to STAGE` | runs the stages from or up to this one |
| `--resume RUN_DIR` | continues this run at its first incomplete stage |
| `--baseline FILE` | reference `journeys-report.json` for the regression rules (overrides `ci.baseline`) |

## The pipeline

| Command | What it does |
|---|---|
| `greenapi run` | the stages in their fixed order: `endpoints > record > mock > model > replay > analyze > simulate > gate`, then the report |
| `greenapi endpoints` | the season-1 analyzer, unchanged, on the target's endpoints ([Season 1](season-1.md)) |
| `greenapi record` | starts the target and its services, plays the journey through the recording proxy |
| `greenapi mock` | imports the dependencies' contracts into Microcks |
| `greenapi model` | loads or generates the Arazzo workflow of each journey |
| `greenapi replay` | replays each workflow with the built-in runner, one `traceparent` per step |
| `greenapi analyze` | assembles calls and traces, computes the metrics, the signals and the footprint |
| `greenapi simulate` | replays an optimised plan against an improved contract served by Microcks |
| `greenapi gate` | evaluates the journey budgets and the regressions |

A single stage after `record` continues the latest run (`greenapi analyze` reuses its recordings and replays); `--resume RUN_DIR` names another run.

Each run writes a folder `reports/greenapi/runs/<YYYYMMDD-HHMMSS>-<profile>/` with `run.json` (manifest), `journeys-report.json`, `summary.md`, `dashboard.html` and the `endpoints/`, `arazzo/`, `plans/`, `contracts/` and `logs/` folders; `reports/greenapi/index.json` lists the runs and `latest.json` names the latest. Raw recordings and traces are deleted after a successful run unless `safety.keep_recordings` is true.

## Other commands

| Command | What it does |
|---|---|
| `greenapi version` | installed version |
| `greenapi init [--dir DIR] [--force]` | writes a `greenapi.yaml` from the project's layout (Maven or Gradle, Spring properties, compose services, OpenAPI files) and prints the environment lines for PowerShell and POSIX shells; an existing file is kept unless `--force` |
| `greenapi doctor [--lab]` | checks Python, PyYAML, the season-1 analyzer, the configuration, the safety settings, the container runtime and its memory, the host memory, the disk, the ports, the images, the Java agent, the JDK and Maven, Spectral; `--lab` adds the Lab checks (sample, offline bundle, solution branches, orchestrator build) |
| `greenapi prefetch` | caches the pinned images (by digest), the Java agent (by checksum) and the wheels; `--export FILE` writes an offline bundle, `--import FILE` restores it on a machine without network, `--include PATH` adds files to the bundle, `--skip-images` and `--skip-wheels` leave parts out |
| `greenapi demo` | plays the bundled quote journey with a talk's cut: `--cut conf\|tia\|lab`, `--from STAGE` continues the latest demo run, `--fallback` shows the pre-generated runs (labelled as such), `--make-fallback` produces them, `--lab-duration 3h\|2h`, `--twin` uses the Python twin, `--cue-sheet` prints the cue sheet |
| `greenapi lab check STEP [--file FILE]` | checkpoint of a Lab step, 0 (environment) to 6; `--file` names the annotated signal list of step 2 (default `signals.md`) |
| `greenapi report [RUN_DIR] [--open]` | renders the dashboard and the summary of a run again from its stored JSON (default: the latest run) |
| `greenapi compare RUN_A RUN_B` | compares two runs (A is the baseline): run folders, report files or run ids |
| `greenapi serve [--port N] [--bind ADDR] [--root DIR]` | serves the run history on loopback (default port 8000), with a comparison page |
| `greenapi clean [--all-runs]` | deletes the raw recordings and traces kept by earlier runs; `--all-runs` also deletes the run folders |
| `greenapi config validate` / `greenapi config show` | validates the configuration / prints it merged, secrets redacted |
| `greenapi plugins list` | lists the registered plugins and their origin |

## Exit codes

| Code | Meaning |
|---|---|
| 0 | everything passed |
| 1 | an endpoint score below `endpoints.min_score` |
| 2 | an ADR deviation |
| 3 | a journey budget exceeded, a regression, or a failed journey |
| 4 | an incomplete observation in strict mode (`ci.strict`, on in the `ci` profile) |
| 5 | invalid input (configuration, contract, workflow, arguments) |
| 6 | environment problem (container runtime, port, memory, missing tool) |
| 130 | interrupted |

When several apply, the highest code wins; 130 wins outright. Every error names its cause and a fix.
