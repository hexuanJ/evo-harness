# EvoHarness Architecture v0.9

EvoHarness is a small, auditable agent runtime.

## Layers

1. Kernel: run lifecycle, event store, replay, agent loop.
2. Policy Plane: workspace path confinement, HTTP allowlist, output-only writes,
   step limits, token budget and context budget.
3. Capability Plane: typed tools, JSON Schema contracts and tool registry.
4. Execution Plane: `ToolExecutor` for schema validation, timeout, bounded retry,
   duration, attempts and secret redaction.
5. Model Plane: OpenAI-compatible chat/tool-call provider with usage capture.
6. Context Plane: deterministic compaction that preserves tool-call pairing.
7. Trace Plane: JSONL event stream for every model and tool action.
8. Graph Plane: explicit business workflow nodes, state, scoped tools, and
   checkpoints.

## Current loop

```text
User task
  -> system policy prompt
  -> context compaction gate
  -> model request
  -> model usage event
  -> tool calls or final answer
  -> schema / timeout / retry execution gate
  -> structured observation
  -> next model request
  -> final answer + JSONL trace
```

## Non-goals in v0

- No automatic source-code self-modification.
- No shell execution.
- No database access.
- No unbounded filesystem access.
- No unconstrained network access.

## Next increments

1. Human approval for dangerous tools.
2. Untrusted external-content framing and prompt-injection guards.
3. Model routing per graph node.
4. Pricing/cost reporting on top of token usage.
5. Candidate artifact patches with human approval.
6. Promotion only after regression passes.
