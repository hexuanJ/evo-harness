# EvoHarness Architecture v0.5

EvoHarness is a small, auditable agent runtime.

## Layers

1. Kernel: run lifecycle, event store, replay, agent loop.
2. Policy Plane: workspace path confinement, HTTP allowlist, output-only writes.
3. Capability Plane: typed tools and tool registry.
4. Model Plane: OpenAI-compatible chat/tool-call provider.
5. Trace Plane: JSONL event stream for every model and tool action.
6. Graph Plane: explicit business workflow nodes, state, scoped tools, and checkpoints.

## Current loop

```text
User task
  -> system policy prompt
  -> model request
  -> tool calls or final answer
  -> policy-checked tool execution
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

1. Graph resume and conditional routing.
2. Graph Eval Runner.
3. Reflection and failure taxonomy.
4. Candidate artifact patches with human approval.
5. Promotion only after regression passes.
