# Season 1: the endpoints stage

[Version française](../../greenapi/saison-1.md) · [Index](README.md)

The first stage of `greenapi run`, `endpoints`, runs the season-1 analyzer (`scripts/green-api-auto-discover.py`, its 123-point model and its rules) unchanged, so the endpoint view of the 2026 tool stays available next to the journey view. Its results appear as one panel of the dashboard and in the `endpoints` block of `journeys-report.json`; its own files stay under the run folder's `endpoints/`.

## How greenapi runs it

* As a subprocess, with `--methods get`: only safe calls.
* Its dashboard switched off: it would write `dashboard/index.html` at the repository root.
* With `--skip-spectral` unless a `spectral` executable is on PATH, so no `npx` or `npm` install is ever triggered; never with `--enable-geoip`.
* A bearer token is read inside the child process from the environment variable named by `target.auth.bearer_env`, so no command line carries it.
* Its exit code 1 means either "below its threshold file" or "error": the stage reads the written report instead of trusting the code.
* The target must be in `safety.allow_hosts`, or the stage refuses to call it.

## Warnings when you run the analyzer yourself

* **It measures every HTTP method by default**: its `--methods` option defaults to `get,post,put,patch,delete` (its help text says `get`). Against a shared or real environment, always pass `--methods get`.
* **It does not verify TLS certificates**: a bearer token given to it could reach an impostor. `greenapi` sends a token only to hosts in `safety.allow_hosts`; do the same by hand.
* It can write `dashboard/index.html` at the repository root, and its Spectral step may install packages through `npx`.

## What "green" means for an endpoint

Green: the season-1 total is at least `endpoints.min_score`, and every measured endpoint passes the per-endpoint season-1 rules that apply to it (DE11 pagination on collections, DE08 fields, DE02/DE03 ETag cache, DE01 compression). API-level rules (DE06, range 206, binary format, LO01, US07) count through the total; architecture rules AR01 to AR05 are not part of the definition.

This is the point of the talks: every endpoint can be green while the journey that chains them is not.

## Labels and units

* Some season-1 labels use official identifiers with other meanings, and two rules have no official identifier: see [the legacy labels](methodology.md#legacy-labels-of-the-season-1-analyzer). Journey reports cite the official identifiers.
* The 123-point model converts bytes with 1024^3 (GiB); journey figures use decimal GB, about 6.9 % higher for the same coefficient.

## ADR checks

With `endpoints.adr_dir`, the season-1 ADR checker (`scripts/adr_rules.py`) checks the decisions recorded in that folder, and `greenapi` adds the `journey_budget` decision (`templates/adr/0011-journey-budget.md`): an ADR that the measures contradict gives exit code 2.
