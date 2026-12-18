# Arazzo subset

[Version française](../../greenapi/arazzo.md) · [Index](README.md)

A journey is an [Arazzo](https://spec.openapis.org/arazzo/latest) workflow. `greenapi` generates it from recorded traffic (`model` stage) or loads yours (`journeys[].arazzo`), then plays it with its built-in runner (`replay` and `simulate` stages). This page lists what both support; anything else fails with exit 5 and names the construct.

## Versions

* Read: Arazzo 1.0.x, and 1.1.0 for the step additions `dependsOn` and `timeout` (milliseconds).
* Written: generated workflows declare `arazzo: 1.0.1`.

## Supported

* `sourceDescriptions` of type `openapi` (a path relative to the workflow, or a URL on an allowed host).
* Steps by `operationId` or `operationPath`, or by `workflowId` of the same document.
* `parameters` (path, query, header, cookie), `requestBody` with a payload and replacements, `components` (parameters, success and failure actions) and reusable `$components.parameters.<name>`.
* `successCriteria` of type `simple` and `regex`; conditions with literals, `== != < <= > >=`, `&& || !`, parentheses, `[index]` and `.property`.
* `onSuccess` and `onFailure` actions `end`, `goto` and `retry` (`retryAfter`, `retryLimit`); a write step is never retried.
* `outputs` of steps and workflows; workflow `dependsOn`; step `dependsOn` and `timeout` (1.1).
* Runtime expressions: `$url`, `$method`, `$statusCode`, `$request.header|query|path.<name>`, `$request.body#/pointer`, `$response.header.<name>`, `$response.body#/pointer`, `$inputs.<name>`, `$outputs.<name>`, `$steps.<id>.outputs.<name>`, `$workflows.<id>.inputs|outputs.<name>`, `$components.parameters.<name>`, each optionally followed by a JSON pointer, and embedded in strings as `{$inputs.id}`.

## Refused

* `sourceDescriptions` of type `arazzo` or AsyncAPI, and steps calling workflows of another document.
* JSONPath and XPath criteria.
* Any other runtime expression or condition construct.

## Runner behaviour

* Each journey run gets its own W3C trace id; each step attempt sends a `traceparent` with its own span id, and `x-greenapi-journey`, `x-greenapi-step`, `x-greenapi-run` and the same keys as `baggage`, so the OpenTelemetry agent carries them to the dependencies' calls.
* Every attempt is kept with its timing and outcome; no captured value is stored.
* Calls go only to hosts in `safety.allow_hosts`; writes need `safety.allow_writes`, except towards the run-scoped Microcks.

## greenapi extensions

| Extension | Where | Meaning |
|---|---|---|
| `x-greenapi-repeat` | step | consecutive repetitions (polling) collapsed into one step: `count`, `varying` fields and `interval_ms`; the runner repeats the call `count` times unless success criteria end it |
| `x-greenapi-stream` | step | `true` or `{timeout: ms}`: the step reads a `text/event-stream` response and succeeds on the first event that meets its success criteria; this is how an event replaces polling in the simulated plan |
| `x-greenapi` | document | generation details: the lineage settings and every inferred link with its confidence |
| `x-greenapi-confidence`, `x-greenapi-candidate` | generated parameter | the confidence of an inferred link, or a candidate link left as an input because its confidence is below `analysis.min_link_confidence` |
| `x-greenapi-secret` | input schema | an input masked at recording (secret header or field): no value is written to the inputs file, supply it when replaying |

## Generated workflows

The generator turns the external calls of a recorded journey into steps. A request value equal to a value returned earlier becomes `$steps.<id>.outputs.<name>` with a confidence label, compared through keyed hashes; short (`analysis.min_value_length`) or common values are never linked. The other values become workflow inputs; their synthetic values go to a separate inputs file, so the workflow holds only JSON pointers, parameter names and runtime expressions. The workflow's `sourceDescriptions` point at the run folder's own copy of the contract (`../contracts/`), so a run folder can be moved or archived as a whole.

The demo keeps its generated workflow as a reviewed golden file: `samples/journey-demo/golden/getQuote.arazzo.yaml`.
