# Troubleshooting

[Version française](../../greenapi/depannage.md) · [Index](README.md)

Start with `greenapi doctor` (`greenapi doctor --lab` for the Lab): every check prints its status and, when it fails, the fix. Every error of the other commands names its cause, a fix and the exit code.

| Symptom | Cause and fix |
|---|---|
| exit 6, "no container runtime" | Docker or Podman is missing or stopped. Start Docker Desktop, or `podman machine start`; choose one with `services.runtime`. |
| exit 6 on memory | Microcks (1 GB limit) and the Collector (256 MB) need room: 8 GB of host memory is the target. On Podman, give the machine more memory (`podman machine set --memory 4096`). |
| exit 6, a port is taken | another process listens on a port of the run. Stop it, or fix ports with `services.ports`. One run at a time per port map: a second run is refused while the first holds the lock (a stale lock is reclaimed). |
| exit 6 offline, an image is missing | `services.offline` is on (the `lab` profile) and the cache lacks a pinned image. On a connected machine: `greenapi prefetch`, then `greenapi prefetch --export bundle.tar`; on the offline one: `greenapi prefetch --import bundle.tar`. |
| the target does not start | check `target.start.command`, `target.start.health` and `target.start.timeout_s`; its output is in the run folder's `logs/`. Build the demo orchestrator first (`mvn -q -f samples/journey-demo/orchestrator/pom.xml package`) or use `greenapi demo --twin`. |
| no traces, or exit 4 in CI | the Java agent did not attach: the target must be a JVM started by `target.start.command` with `target.java_agent: true` (the agent goes through `JAVA_TOOL_OPTIONS`). For a non-JVM target, set `target.java_agent: false`: the proxy still records the calls. |
| "host … is not in safety.allow_hosts" | `greenapi` calls only allowed hosts. Add the host to `safety.allow_hosts` only if it is safe to call. |
| "… is a write and safety.allow_writes is false" | the journey has POST, PUT, PATCH or DELETE steps. Allow writes only against a disposable target with synthetic data. |
| import into a shared Microcks refused | `services.microcks.mode: url` points at a named instance; set `services.microcks.allow_import_on_named: true` if importing there is intended, or use `mode: auto`. |
| the season-1 analyzer, run by hand, sent POST or DELETE | it measures every HTTP method by default: pass `--methods get` against shared environments (see [Season 1](season-1.md)). It does not verify TLS certificates either, which is why `greenapi` sends a bearer token only to the hosts of `safety.allow_hosts`; run by hand, give it a token only for those hosts. |
| a run was interrupted | the raw recordings are kept for a failed or interrupted run: `greenapi run --resume RUN_DIR` continues it, and a single stage such as `greenapi analyze` continues the latest run. |
| "Run directory already exists" | two runs started within the same second (run ids have one-second resolution); start again. |
| every endpoint is green, the journey fails its budget | expected: the journey is the unit. Read the signals of the journey report; each links to its rule and ADR template. |
| no carbon figure | `methodology.carbon_intensity_g_per_kwh` has no default; set a cited value with `low`, `high`, `source` and `year`. |
| Windows | use `greenapi.cmd` or `python -m greenapi`; `greenapi init` prints the PowerShell lines of the environment variables; set `PYTHONUTF8=1` if the console mangles accents. |

Report a problem with the output of `greenapi --json doctor` and the run's `run.json` and `logs/`: they hold no captured value.
