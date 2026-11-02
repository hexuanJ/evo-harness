# EvoHarness Architecture v0.10

EvoHarness is a small, auditable agent runtime.

## Layers

1. Kernel: run lifecycle, event store, replay, agent loop.
2. Policy Plane: workspace path confinement, HTTP allowlist, output-only writes,
   step limits, token budget, context budget and approval requirements.
3. Capability Plane: typed tools, JSON Schema contracts and tool registry.
4. Execution Plane: `ToolExecutor` for schema validation, approval, timeout,
   bounded retry, duration, attempts and secret redaction.
5. Model Plane: OpenAI-compatible chat/tool-call provider with usage capture.
6. Context Plane: deterministic compaction that preserves tool-call pairing.
7. Content Plane: untrusted data framing, lexical injection flags and graph
   provenance.
8. Trace Plane: JSONL event stream for every model and tool action.
9. Graph Plane: explicit business workflow nodes, raw deterministic state,
   model-facing guarded templates, scoped tools, and checkpoints.

## Current loop

```text
User task
  -> system policy prompt
  -> context compaction gate
  -> model request
  -> model usage / estimated cost event
  -> tool calls or final answer
  -> schema / approval / timeout / retry execution gate
  -> structured observation
  -> untrusted framing and injection scan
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

1. Persistent, signed approval decisions.
2. Model routing per graph node.
3. Cost configuration files and price-source versioning.
4. Candidate artifact patches with human approval.
5. Promotion only after regression passes.
6. Semantic/LLM-judge checks behind the deterministic verifier gate.
