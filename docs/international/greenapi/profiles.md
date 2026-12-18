# Profiles

[Version française](../../greenapi/profils.md) · [Index](README.md)

A profile is a set of defaults chosen with `--profile NAME` or the `profile` key. It applies before `greenapi.yaml`, so the file, the environment and `--set` can still change any value (see the [configuration reference](configuration.md)).

| Profile | For | What it changes |
|---|---|---|
| `local` | a developer's machine (default) | nothing: the defaults keep writes refused, raw data deleted after a successful run, the dashboard closed |
| `demo` | the talks and a first look | French report opened at the end (`report.lang: fr`, `report.open: true`); writes allowed (`safety.allow_writes: true`) because the demo's data is synthetic and every host is loopback; raw recordings kept (`safety.keep_recordings: true`) so a run can resume |
| `ci` | pipelines | strict observation (`ci.strict: true`: an incomplete observation is exit 4); no browser. Writes stay refused: a journey with POST, PUT, PATCH or DELETE steps against the API started by the job needs `safety: {allow_writes: true}` in `greenapi.yaml`, a decision of the repository |
| `lab` | the Hands-on Lab | as `demo` without opening the browser, and offline (`services.offline: true`): images and dependencies come from the cache or the bundle restored by `greenapi prefetch --import` |

Without a `greenapi.yaml` in the current folder, the `demo` and `lab` profiles use the bundled demo configuration `samples/journey-demo/greenapi.yaml`; the other profiles report the missing file with exit 5.

Every run records its profile in `run.json` and in its folder name (`<YYYYMMDD-HHMMSS>-<profile>`).
