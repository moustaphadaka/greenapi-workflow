# Plugins

[Version française](../../greenapi/plugins.md) · [Index](README.md)

A plugin is a Python module that declares the plugin API version it was written for and registers objects in `greenapi`'s registry. Plugins execute code: review them like code.

```python
# my_signals.py
PLUGIN_API = 1


class ChattyRetryDetector:
    name = "chatty_retry"

    def detect(self, data):
        findings = []
        for run in data.runs():
            ...  # count, never copy values
        return findings


def register(registry):
    registry.register("signal_detector", "chatty_retry", ChattyRetryDetector())
```

Load it from `greenapi.yaml` (the module must be importable, for example next to the configuration or installed):

```yaml
plugins:
  - my_signals
```

or from a package's entry point in the `greenapi.plugins` group. `greenapi plugins list` shows every registered plugin and its origin.

## Rules

* `PLUGIN_API` must equal the tool's (1 in this version); a plugin declaring another version is refused with a clear message, before anything runs.
* `register(registry)` calls `registry.register(kind, name, plugin)`; names are unique per kind, so a plugin cannot silently replace a built-in.
* A plugin must not keep captured values: findings and outputs hold counts, operations, field paths and parameter names only (see [Data protection](data-protection.md)).

## Kinds

| Kind | Interface | Used by |
|---|---|---|
| `signal_detector` | `name`; `detect(data) -> list of findings` | the `analyze` stage, after the built-in detectors |
| `traffic_source` | `name`; `run(context)` | the `record` stage, chosen by `record.source` |
| `renderer` | `name`; `render(context) -> Path or None` | every run and `greenapi report`: may write more files in the run folder |
| `stage` | `name`; `run(context) -> StageResult` | registered and listed; the order of `greenapi run` is fixed (`endpoints > record > mock > model > replay > analyze > simulate > gate`), so a stage under a new name is not run by the command line in this version |
| `observer` | `name`; `start(context)`, `stop()` | registered and listed; reserved for later versions |

### Signal detectors

`detect` receives the journey's assembled runs (`data.runs()`, each with its calls and timings), the thresholds of `analysis.signals` (`data.threshold(kind, name)`) and the contracts. Each finding is a mapping:

```python
{
    "kind": "chatty_retry",
    "confidence": "medium",            # high, medium or low
    "assessable": True,
    "evidence": {"operation": "GET /prices/{id}", "calls": 6},
    "savings": {"calls": 4, "bytes": 0, "ms": 120},
    "recommendation": {"action": "review", "parameters": {}, "priority": "medium", "summary": "..."},
}
```

The framework adds the signal id and the anchors: a kind outside the built-in list has no official rule and is labelled "analyzer extension". `analysis.disabled` turns a kind off; `analysis.min_confidence` decides which confidence counts in a budget's `forbid`.

### Renderers

`render(context)` receives the run folder (`context.run_dir`), the report (`context.report`), the run manifest (`context.manifest`), the language (`context.lang`) and the project name; a failing renderer is reported without failing the run.
