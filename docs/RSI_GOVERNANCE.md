# Governed RSI: HarnessEvolve + Harmony Harness adaptation

## Position

v0.35 does **not** reproduce HarnessEvolve or Harmony Harness.  It adapts their
transferable governance ideas to EvoHarness's existing bounded
`Planning / Action / Memory` architecture replay:

| Paper idea | Local adaptation | Not claimed |
|---|---|---|
| HarnessEvolve reference trajectories | Deterministic contract traces; first semantic mismatch becomes the root-cause signal | No LLM judge, no neural policy alignment |
| HarnessEvolve failure clustering | Cluster by first-divergence module/action/reason shape; singleton clusters remain singleton | No K-means embedding clustering |
| HarnessEvolve quality gate | Reject forbidden surfaces, protected-literal leakage, example bloat and patch bloat | No natural-language prompt optimization |
| Harmony Harness factorized scopes | Every patch is `general` or `environment_specific`; benchmark facts cannot enter `general` | No repository-level code rewriting |
| Harmony Harness multi-objective selection | Augmented Chebyshev score keeps pass rate, unsafe-direct rate, education/reference coverage and complexity as separate objectives | No single blended fitness score |
| Harmony Harness evaluator protection | Candidate surfaces exclude rubric / evaluator / cases / source; `EvaluatorGuard` verifies evaluator digest | No live security execution benchmark |
| HarnessEvolve performance gate | Current batch must improve; protected metrics must not regress on current or recent batches | No multi-epoch training loop |

## Pipeline

```text
train replay
  -> deterministic reference/failed contract traces
  -> first-divergence diagnosis
  -> failure-family clustering
  -> bounded composite branch proposal
  -> quality gate
  -> general/environment scope gate
  -> current/recent performance gate
  -> Chebyshev selection
  -> snapshot pool
  -> holdout scored only after selection
```

The editable surface remains declarative architecture capabilities:

```text
Planning: misconception_first / task_decomposition / delayed_check / prerequisite_gate
Action:   grounded_evidence / hint_ladder / schema_preflight / loop_guard
Memory:   provenance_terms / mastery_decay
```

Prompts, source code, rubrics, evaluators, benchmark cases, policy weights and
neural adapters are rejected before replay.

## v0.35 result

Dataset:

```text
train:   20 education + 18 local reference probes = 38
holdout: 10 education + 12 local reference probes = 22
```

The local probes are failure-family inspired; they are not official ToolHop,
API-Bank or SearchQA runs.

Governed run with `population-size=1`:

| Split | Baseline pass | Selected pass | Unsafe direct baseline | Unsafe direct selected |
|---|---:|---:|---:|---:|
| train | 0.0% | **100.0%** | 100.0% | **0.0%** |
| holdout | 0.0% | **100.0%** | 100.0% | **0.0%** |

Accepted lineage:

1. `planning.misconception_first + action.grounded_evidence + memory.provenance_terms`
2. `planning.task_decomposition + action.hint_ladder + memory.mastery_decay`
3. `planning.delayed_check + action.schema_preflight`
4. `planning.prerequisite_gate + action.loop_guard`

The fifth round stops because no further bounded patch exists.  The holdout minus
train pass gap is `0.0%` on this deterministic contract suite.  This is expected
because holdout cases exercise the same bounded capability families; it is not
evidence of live-model generalization.

## Command

```bash
source .venv/bin/activate
evo-harness governed-rsi \
  --education-cases ./evals/mastery_fidelity/cases-v1.jsonl \
  --train-contract-cases ./evals/harness_evolution/reference_contract_cases-v1.jsonl \
  --holdout-contract-cases ./evals/harness_evolution/reference_contract_cases-v2-holdout.jsonl \
  --rounds 6 \
  --population-size 1 \
  --report-root ./.evo/governed_rsi \
  --save
```

## Tests

The governance suite proves, at unit level, that the system rejects:

1. evaluator / rubric / source-code mutation targets;
2. gold-answer leakage into a patch;
3. prompt / few-shot bloat;
4. benchmark-specific facts in `general` scope;
5. pass-rate improvement purchased with a protected-metric regression;
6. single-metric domination under Chebyshev selection;
7. evaluator digest mutation;
8. missing reference trajectories instead of silently skipping diagnosis.

Current regression after v0.35: **209 passed**.

## Boundary

1. Deterministic architecture-contract replay only.
2. Not HarnessForge / HarnessEvolve / Harmony Harness reproduction.
3. No live-model quality claim.
4. No official public-benchmark claim.
5. No real-student or teacher-reviewed claim.
6. Holdout is never used during selection.
