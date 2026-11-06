# EvoHarness Architecture v0.14

EvoHarness is a small, auditable agent runtime.

## Layers

1. Kernel: run lifecycle, event store, replay, agent loop.
2. Policy Plane: workspace path confinement, HTTP allowlist, output-only writes,
   step limits, token budget, context budget and approval requirements.
3. Capability Plane: typed tools, JSON Schema contracts and tool registry.
4. Execution Plane: `ToolExecutor` for schema validation, approval, timeout,
   bounded retry, duration, attempts and secret redaction.
5. Model Plane: OpenAI-compatible chat/tool-call provider with usage capture.
6. Routing Plane: versioned model roles resolved before graph execution.
7. Context Plane: deterministic compaction that preserves tool-call pairing.
8. Content Plane: untrusted data framing, lexical injection flags and graph
   provenance.
9. Trace Plane: JSONL event stream for every model and tool action.
10. Graph Plane: explicit business workflow nodes, raw deterministic state,
    model-facing guarded templates, scoped tools, and checkpoints.
11. Experiment Plane: paired routing A/B reports with isolated workspaces and
    conservative promotion decisions.
12. Promotion Plane: append-only routing history, atomic active pointer,
    named approval metadata, semantic hash guards and rollback snapshots.
13. Education Benchmark Plane: material-grounded cases, pedagogical hard checks,
    tag slices and combined cost/quality reports.

## Current loop

```text
User task
  -> system policy prompt
  -> context compaction gate
  -> resolved model route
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

1. Signed approval payloads and external approval-service integration.
2. Candidate skill/graph patch promotion with the same gate contract.
3. Semantic/LLM-judge checks behind the deterministic verifier gate.
4. Larger routing eval sets and production shadow traffic.
5. Automatic canary analysis after promotion.
