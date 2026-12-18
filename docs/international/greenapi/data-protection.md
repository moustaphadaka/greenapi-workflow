# Data protection

[Version française](../../greenapi/donnees.md) · [Index](README.md)

`greenapi` measures the shape of exchanges, not their content. Only the structure of the exchanges and hashes of the values are kept, by default and always in the demo.

## What a run keeps

* For each call: the method, the path template (`/quotes/{id}`), the status, the sizes on the wire and decoded, the timings, the header names, and the field paths (JSON pointers) of the bodies, query strings and paths.
* For each value: a keyed hash (HMAC-SHA256). The key is drawn at random for each run, kept in memory and never written, so a hash cannot be checked against guessed values after the run, nor compared across runs. Within a run, hashes are what links a value returned by one call to its use by a later call.
* Secret headers are masked without a hash: `Authorization`, `Proxy-Authorization`, `Cookie`, `Set-Cookie` and those of `safety.secret_headers`. Fields of `safety.secret_fields` are masked without a hash too.
* Other header values are hashed, except a short list kept in clear because it describes the exchange: `Content-Type`, `Content-Length`, `Content-Encoding`, `Cache-Control`, `Accept-Encoding`.
* Known synthetic values (the journey's inputs file, the contracts' examples) may appear in clear, for example the ids of a batch call; nothing else does.

Reports, summaries, dashboards, generated workflows and signals hold no captured value; a test checks it on the demo.

## Raw data and its lifecycle

* Raw recordings (HAR) and traces (OTLP JSON) are written to the run folder's `recordings/` and `traces/` while the run lasts. With the default settings they hold the same masked and hashed data, no body in clear; with `safety.capture_bodies: true` the recordings also keep the dependencies' response bodies (see Mocks below).
* After a successful run they are deleted, unless `safety.keep_recordings` is true (the `demo` and `lab` profiles keep them so a run can resume). After a failed or interrupted run they stay, for `--resume`.
* `greenapi clean` deletes the raw data kept by earlier runs; `greenapi clean --all-runs` deletes the run folders too.
* `report.keep_runs` bounds the history (20 runs by default); fallback runs prepared for the talks are never pruned.
* In CI, only `dashboard.html`, `journeys-report.json` and `summary.md` are published.

## Mocks

With `safety.capture_bodies: false` (the default), Microcks answers with the examples of the contracts, and recordings hold no response body. `true` keeps the dependencies' response bodies in the raw recordings so they can be added to the mocks as examples: use it only with synthetic traffic, and keep `safety.keep_recordings` false so they are deleted after the run. The restitution files still hold no captured value.

## Secrets and the network

* A bearer token comes from the environment variable named by `target.auth.bearer_env`; it is never written, logged or passed on a command line, and it is sent only to allowed hosts.
* `run.json` records the configuration with secrets redacted.
* Everything listens on loopback (`safety.bind: 127.0.0.1`); another address prints a warning. Microcks and the Collector are started for the run and removed afterwards.
* Calls go only to `safety.allow_hosts`, and writes need `safety.allow_writes`, except towards the run-scoped Microcks.

## Your responsibility

Use synthetic data and non-production environments. `greenapi.yaml` and plugins run code: review them like code. The season-1 analyzer does not verify TLS certificates, so `greenapi` sends a bearer token only to the hosts of `safety.allow_hosts`: the endpoints stage refuses any other target before the analyzer starts. Run by hand, the analyzer also measures every HTTP method by default: see [Season 1](season-1.md).
