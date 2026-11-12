# EvoHarness Architecture v0.29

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
14. Retrieval Plane: local chunk ingestion, deterministic BM25 scoring,
    source citation and untrusted evidence framing.
15. Self-Improvement Plane: failure-driven candidate patches, isolated A/B
    evaluation, proposal hashes, human approval and active patch pointers.
16. Education Plane: learner memory, intent routing, pedagogical policy,
    multi-turn tutoring plans, evidence-quality gates and online monitor scores.
17. Episode Benchmark Plane: multi-turn scripts, turn-level checks, retrieval
    diagnostics and pass/fail reports.
18. Education RSI Plane: monitor-derived policy candidates, baseline/candidate
    replay, regression gates, approval hashes and active policy pointers.
19. Education Output Review Plane: post-execution extraction of the final
    explanation/worksheet, planner terminology contract and tool errors, followed
    by deterministic pedagogical review before an online score is persisted.
20. Teacher Rubric Plane: bounded semantic review of conceptual accuracy,
    clarity, grade fit, misconception handling, engagement and evidence use;
    scores are validated and locally recomputed before monitor integration.
21. Learner Simulation Plane: persona-driven adaptive student turns that consume
    executed artefacts, hard reviews, monitor scores, mastery and misconception
    state before choosing the next learning action.
22. Tool Interop Plane: stdio MCP discovery/calling projected into the native
    ToolRegistry; remote calls remain inside schema, approval, timeout, redaction
    and trace governance.
23. Reliability Plane: repeated graph-eval execution, pass@k / pass^k, per-case
    consistency, token/duration variance, executor circuit breaking and single-
    variable ablation metadata.
24. Pedagogy Plane: BKT knowledge tracing, five-level hint elicitation,
    misconception-aware depth reduction and prerequisite mastery gating.
25. Context Fidelity Plane: deterministic critical-entity retention checks for
    compaction, with lost entities exposed in trace events.
26. Tutor Benchmark Plane: MathTutorBench-style task labels, structured
    misconception records, delayed post-tests and quiz difficulty mixes.
27. Safety Reliability Plane: side-effect classes, idempotency keys, effect store,
    ok/failed/in_doubt outcomes, repeated-call loop detection, provenance-aware
    learner memory and mastery decay.
28. RSI Governance Plane: editable-policy allowlist, safe bounds, stable candidate
    attribution, policy archive, red-team patch rejection.
29. Education Process Plane: argument accuracy for tool parameters, RAG corpus
    freshness, difficulty/task slices and education readiness reporting.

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

1. Embedding / hybrid retrieval behind the same RAG tool contract, compared on
   the new retrieval benchmark.
2. HTTP MCP transport and reconnect/session lifecycle hardening.
3. Naive-ReAct baseline runs on larger deterministic subsets and the full
   12-case education set repeated five times.
4. Signed approval payloads and external approval-service integration.
5. Generalize RSI candidate patches to skill prompts and graph definitions.
6. Teacher-facing rubric signals inside the promotion gate.
