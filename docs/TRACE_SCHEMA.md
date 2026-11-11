# Trace Schema

Every runtime event is one JSONL line. The envelope is stable.

```json
{
  "event_id": "hex",
  "type": "tool.call.finished",
  "run_id": "hex",
  "parent_id": "hex or null",
  "timestamp": 1760000000.123456,
  "data": {}
}
```

- `type`: dot-separated event name.
- `run_id`: one AgentLoop or Graph run. Graph LLM nodes use the same `run_id`.
- `parent_id`: causal parent, usually `model.request.started`.
- `timestamp`: Unix seconds.
- `data`: payload, described below.

Graph LLM nodes use lifecycle prefix `graph.agent.*`; standalone AgentLoop uses
`run.*`.

## Six semantic classes

| Required semantic class | EvoHarness events |
|---|---|
| message | `run.model.request.started`, `run.model.response.received`, `graph.llm.started`, `graph.llm.finished` |
| tool_call | `tool.call.started`, `graph.tool.started` |
| tool_result | `tool.call.finished`, `graph.tool.finished` |
| state_change | `graph.started`, `graph.node.started`, `graph.node.completed`, `graph.completed`, `graph.resumed`, plus checkpoint path fields in completed events |
| diagnostic | validation, approval, untrusted wrapping, injection flags, timeout, retry, circuit, failures, usage/cost |
| final_outcome | `run.completed`, `run.stopped.max_steps`, `run.stopped.token_budget`, `graph.completed`, `graph.failed`, plus GraphEvalReport files |

## Message events

### `*.model.request.started`

Before each model call.

| Field | Type | Meaning |
|---|---|---|
| `step` | int | Zero-based loop step |
| `messages` | array | Exact guarded messages sent to the provider |

### `model.request.failed`

Provider or transport failure.

| Field | Type | Meaning |
|---|---|---|
| `step` | int | Loop step |
| `error` | string | Redacted exception text |

### `model.response.received`

Raw provider message before tool execution.

| Field | Type | Meaning |
|---|---|---|
| `step` | int | Loop step |
| `message` | object | Assistant message, including optional `tool_calls` |

### `graph.llm.started`

LLM graph node entry.

| Field | Type | Meaning |
|---|---|---|
| `node` | string | Node name |
| `task` | string | Rendered guarded task |
| `model_role` | string | Logical model role |
| `model` | string | Resolved model name |
| `temperature` | number or null | Resolved temperature |
| `routing_source` | string | Config/default source |

### `graph.llm.finished`

LLM graph node exit.

| Field | Type | Meaning |
|---|---|---|
| `node` | string | Node name |
| `output` | object | Raw deterministic node output |
| `usage` | object | Node usage |

## Tool call events

### `tool.call.started`

AgentLoop tool call request.

| Field | Type | Meaning |
|---|---|---|
| `step` | int | Loop step |
| `call_id` | string | Provider call id |
| `tool` | string | Tool name |
| `args` | object | Secret-redacted arguments |

### `graph.tool.started`

Graph tool node call request.

Fields: `node`, `tool`, redacted `args`.

### `tool.call.finished`

Authoritative tool result for AgentLoop.

| Field | Type | Meaning |
|---|---|---|
| `observation.ok` | bool | Handler/tool result success |
| `observation.data` | any | Structured result |
| `observation.error` | string or null | Redacted error |
| `duration_seconds` | float | Whole execution gate duration |
| `attempts` | int | Attempts used |
| `validation_passed` | bool | Schema validation result |
| `approval_required` | bool | Whether approval gate ran |
| `untrusted_wrapped` | bool | Result wrapped as untrusted |
| `injection_flags` | array | Lexical guard findings |
| `circuit_state` | string | `closed`, `open`, `half_open`, `disabled`, `unknown` |
| `ablations` | array | Disabled mechanisms for controlled experiments |

### `graph.tool.finished`

Authoritative tool result for GraphRunner. Same diagnostic fields, plus `node`.

## Tool diagnostics

| Event | Trigger | Extra fields |
|---|---|---|
| `tool.call.validation.failed` | Schema rejected before handler | `errors` |
| `tool.call.approval.approved` / `.denied` | Approval gate decision | approver, decision id, reason |
| `tool.call.untrusted.wrapped` | Tool result wrapped | tool |
| `tool.call.untrusted.flagged` | Injection scan found flags | `flags` |
| `tool.call.circuit.open` | Repeated failures opened circuit | `state` |
| `tool.call.timeout` | Handler exceeded timeout | `timeout_seconds` |
| `tool.call.retry` | More than one attempt | `attempts` |
| `graph.tool.untrusted.marked` | Raw graph output marked untrusted by path | `state_paths` |

MCP tools are not special-cased in trace: they appear as normal
`tool.call.*` events after projection into the registry.

## State change and lifecycle

| Event | Fields |
|---|---|
| `graph.started` | graph id/name, scenario, skill id, inputs, workspace |
| `graph.node.started` | node, kind, attempt, next node, resumed |
| `graph.node.retry` | node, attempt |
| `graph.node.completed` | node, raw output, next node, checkpoint path |
| `graph.resumed` | active node and checkpoint context |
| `graph.completed` | executed nodes, final output, duration, usage/cost, node models |
| `graph.failed` | active node, executed nodes, error, `failure_type` |
| `context.compacted` | before/after messages and chars, strategy |
| `context.compaction.fidelity` | critical entity count, retained count, retention rate, lost entities |

Graph full state is not serialized in every event. The checkpoint JSON is the
durable state snapshot; trace links to it through completed node events.

## Final outcomes

| Event | Meaning |
|---|---|
| `run.completed` | AgentLoop produced final answer |
| `run.stopped.max_steps` | Step limit reached |
| `run.stopped.token_budget` | Token budget reached |
| `run.stopped.cost_budget` | Estimated known-price cost reached policy cap |
| `graph.completed` | Graph reached `END` and passed structural checks |
| `graph.failed` | Graph failed; `failure_type` is the first diagnostic |

GraphEvalReport is the acceptance outcome. It links `run_id`, `trace_path`,
checkpoint, verifications, usage and cost.

## Consumers

- `evo-harness replay` prints the JSONL stream.
- `GraphEvalRunner` derives tool pairing and untrusted counters.
- `graph doctor` derives failure taxonomy and resume target.
- `graph eval summary` derives pass/check/cost aggregates.
- `graph eval stability` derives pass@k, pass^k, consistency, token variance.
- Education online monitor consumes executed artefacts and emits separate
  score JSONL.

## Controlled ablation

`--ablate` sets `ablations` in `tool.call.finished` / `graph.tool.finished`.
Supported values:

```text
schema_validation
timeout
retry
content_guard
circuit_breaker
```

Approval is intentionally not ablatable. Safety governance is the baseline, not
an experimental feature.

Education plans also expose a semantic `mathtutor_task` label.  This is stored
in eval reports rather than emitted as a separate trace event.
