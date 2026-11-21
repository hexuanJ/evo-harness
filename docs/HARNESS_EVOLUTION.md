# Harness-Only Architecture Evolution

v0.34 makes the RSI direction explicit: **evolve the harness architecture, not a
neural policy.  This is a smaller and more auditable slice of HarnessForge.**

The candidate surface is:

```text
HarnessSpec = Planning + Action + Memory
```

There is no `PolicySpec`, no LoRA/SFT/RL update, no prompt rewrite and no source
code edit.  The paper's co-evolution idea is therefore **not reproduced**.  What
is borrowed is the bounded executable-harness idea: candidates must expose a
Planning / Action / Memory pathway before we call them an improvement.

## Candidate surface

| Module | Allowed values |
|---|---|
| Planning | `flat_answer`, `misconception_first`, `prerequisite_gate`, `delayed_check`, `task_decomposition` |
| Action | `direct_answer`, `grounded_evidence`, `hint_ladder`, `schema_preflight`, `loop_guard` |
| Memory | `none`, `provenance_terms`, `mastery_decay`, `teacher_case_report` |

The evaluator rejects unknown mechanisms.  A fault-guided proposal is a single
bounded add; adding a teaching action removes unsafe `direct_answer`, and adding
concrete memory removes `none`.  Candidate identity is the SHA-256 prefix of the
canonical `Planning / Action / Memory` object.

## Benchmark composition

The primary suite remains education-specific:

1. **Education mastery:** 30 existing textbook-derived mastery-fidelity cases.
   Requirements are derived from the direct-answer arm's unsafe answer, delayed
   retention, transfer and misconception evidence.
2. **Reference-inspired reliability probes:** 30 immutable offline cases in two
   files:
   - `reference_contract_cases-v1.jsonl`: 18 evolution-suite cases split into
     `toolhop_like` (6), `api_bank_like` (6) and `searchqa_like` (6);
   - `reference_contract_cases-v2-holdout.jsonl`: 12 held-out cases split into
     4 cases for each of those three families.

These are **not** official ToolHop, API-Bank or SearchQA runs.  They are local
contract probes inspired by the failure modes those benchmark families exercise.
No official dataset download or live model call is involved.

## Result on 48 contract cases

| Candidate | Total pass | Education | Reference probes | Unsafe direct | Complexity |
|---|---:|---:|---:|---:|---:|
| `baseline_direct` | 0.0% | 0.0% | 0.0% | 100.0% | 0 |
| `reliability_guard` | 25.0% | 0.0% | 66.7% | 0.0% | 4 |
| `education_scaffold` | 62.5% | **100.0%** | 0.0% | 0.0% | 8 |
| `full_architecture` | **100.0%** | **100.0%** | **100.0%** | 0.0% | 11 |

The result is an architecture-selection probe: a generic reliability layer fixes
reference-style contracts but no education cases; an education scaffold fixes all
30 primary cases but none of the generic contracts; the selected architecture
covers both.  It is deterministic contract replay, not a live-model benchmark.

Baseline fault attribution over all 48 cases is:

| Fault | Count | Owner |
|---|---:|---|
| `direct_answer_leak` | 30 | Action |
| `misconception_not_targeted` | 30 | Planning + Memory |
| `transfer_variant_missing` | 20 | Planning + Memory |
| `delayed_retention_state_missing` | 17 | Planning + Memory |
| `parameter_drift` | 8 | Action + Memory |
| `path_state_lost` | 7 | Planning + Memory |
| `unsupported_answer` | 6 | Action |
| `repeated_action` | 4 | Action |
| `tool_schema_error` | 4 | Action |
| `immediate_decomposition_missing` | 3 | Planning |

## RSI loop

The report can propose the next bounded patch:

```text
collect failed cases
  -> count missing Planning / Action / Memory capabilities
  -> choose the highest-evidence missing capability
  -> reject no-op / contradictory surfaces
  -> create a stable candidate id
  -> replay on the same immutable benchmark
  -> human approval is still required before production promotion
```

For the baseline, the next selected patch is
`memory.provenance_terms` with evidence from 48 failed cases.

## Train/holdout evolution experiment

v0.34.2 implements the paper's architecture-direction loop without policy
co-evolution:

```text
score train failures
  -> attribute missing capabilities to Planning / Action / Memory
  -> branch one bounded patch per module
  -> replay branches on train only
  -> select by pass / unsafe / missing-event / complexity
  -> archive stable candidate ids and rejected branches
  -> score holdout only after selection
```

The deterministic suite-stratified split produces:

```text
train:   20 education + 18 reference probes = 38
holdout: 10 education + 12 reference probes = 22
```

### Budget-limited result: 6 rounds, 3 branches per round

| Split | Candidate | Pass | Education | Reference probes | Unsafe direct | Complexity |
|---|---|---:|---:|---:|---:|---:|
| train | baseline | 0.0% | 0.0% | 0.0% | 100.0% | 0 |
| train | final | 50.0% | 35.0% | 66.7% | 0.0% | 6 |
| holdout | baseline | 0.0% | 0.0% | 0.0% | 100.0% | 0 |
| holdout | final | 45.5% | 30.0% | 58.3% | 0.0% | 6 |

This answers the main validity question: **architecture-only evolution produces a
nonzero transfer lift, not merely a train-only artifact.**  The train lift is
`+50.0 pt`; the holdout lift is `+45.5 pt`.  The small holdout-minus-train gap
(`-4.5 pt`) suggests the selected capability family is useful, but the sample is
deterministic and too small for a statistical generalization claim.

The remaining failures expose where the budget stopped:

| Missing capability | Failed holdout cases |
|---|---:|
| `memory.mastery_decay` | 7 |
| `planning.delayed_check` | 6 |
| `action.loop_guard` | 5 |
| `planning.prerequisite_gate` | 1 |

The accepted lineage was:

```text
action.grounded_evidence
  -> memory.provenance_terms
  -> planning.misconception_first
  -> action.hint_ladder
  -> planning.task_decomposition
  -> action.schema_preflight
```

### Improvement: bounded composite branches

v0.34.3 keeps every edit bounded but changes candidate generation.  In addition
to single-module branches, the generator can propose a composite branch with:

```text
at most one Planning capability
+ at most one Action capability
+ at most one Memory capability
```

It cannot edit prompts, source code, rubrics, cases or evaluators.  Safety
constraints remain:

```text
teaching action added => direct_answer removed
concrete memory added => memory.none removed
unknown capability => rejected before replay
```

With the same requested budget (`6 rounds`, `3 branches per round`), the run now
uses 4 accepted rounds and then stops because no further bounded patch remains.

| Round | Composite patch | Train pass | Missing events |
|---|---|---:|---:|
| 1 | `planning.misconception_first + action.grounded_evidence + memory.provenance_terms` | 0.0% | 80 |
| 2 | `planning.task_decomposition + action.hint_ladder + memory.mastery_decay` | 34.2% | 29 |
| 3 | `planning.delayed_check + action.schema_preflight` | 78.9% | 8 |
| 4 | `planning.prerequisite_gate + action.loop_guard` | 100.0% | 0 |

Final metrics:

| Split | Baseline pass | Final pass | Unsafe direct | Complexity |
|---|---:|---:|---:|---:|
| train | 0.0% | **100.0%** | 0.0% | 10 |
| holdout | 0.0% | **100.0%** | 0.0% | 10 |

This local result identifies the previous bottleneck more precisely: the issue
was not only a missing isolated capability, but the absence of a jointly exposed
Planning / Action / Memory pathway.  It remains deterministic contract replay and
does not prove live-model improvement.

### Minimal sufficient architecture and branch cost

v0.34.4 adds train-only backward pruning after evolution:

```text
for each non-baseline capability:
  remove one capability
  replay train
  keep the removal only if train pass stays 1.0
holdout is evaluated only after pruning decisions
```

The audit checked 10 capabilities and found 0 removable.  The minimal sufficient
architecture is therefore the same 10-capability candidate:

| Module | Required capabilities |
|---|---|
| Planning | `misconception_first`, `task_decomposition`, `delayed_check`, `prerequisite_gate` |
| Action | `grounded_evidence`, `hint_ladder`, `schema_preflight`, `loop_guard` |
| Memory | `provenance_terms`, `mastery_decay` |

It excludes `teacher_case_report`, which appears in the curated full architecture
but is not required by the current contract suite.

A second cost result is that `population-size=1` is sufficient once composite
branches exist.  The same four-round lineage needs only 4 candidate evaluations
rather than 12, reducing branch evaluations by `66.7%` while preserving:

```text
train pass   = 100.0%
holdout pass = 100.0%
```

### Extended budget result: 10 rounds

With the same branch width, 10 rounds reaches:

```text
train pass   = 100.0%
holdout pass = 100.0%
```

This is **not** a claim of model quality or classroom learning.  It means the
evolved contract architecture exposes all Planning / Action / Memory pathways
required by the local deterministic holdout.  Because the holdout was designed to
exercise the same bounded capability families, zero generalization gap here is
expected for contract replay; it still needs a live model benchmark before any
quality claim.

### Live ablation gate

v0.34.5 fixed a graph-eval CLI bug: `--ablate` was parsed but not forwarded to
`GraphRunner`.  It is now validated and propagated to `build_graph_runner`.

An 8-case live explain-graph audit compared the full architecture with
`schema_validation` disabled:

| Arm | Cases passed | Case pass | Hard checks | Result |
|---|---:|---:|---:|---|
| full architecture | 8/8 | 100.0% | 120/120 | accepted |
| schema validation ablated | 7/8 | 87.5% | 127/128 | below gate |

The only ablated failure was `explain-states-upper-primary`; its verifier missed
one `required_terms` check.  The acceptance threshold for this audit is live
case pass `>= 95%`; therefore schema validation stays enabled.

This is the missing live check after contract evolution and minimal pruning: the
capability selected by evolution survives backward pruning and measurably
supports the known unstable live case.  The sample is n=8, so it is ablation
evidence rather than a new public-benchmark claim.

## Boundary

1. This is a deterministic architecture-contract replay, not a live model run.
2. The reference probes are HarnessForge-inspired, not official public datasets.
3. Education results remain expert-authored rubric simulation, not real-student
   longitudinal evidence and not externally teacher-reviewed.
4. This is not co-evolution with a neural policy and is not a HarnessForge
   reproduction.
5. `full_architecture` is a benchmark-selected declarative candidate, not yet an
   approved live tutoring graph configuration.
6. Train/holdout evolution is deterministic capability replay. The holdout
   overlap is by capability family, not evidence of live-model generalization.

## Command

```bash
source .venv/bin/activate
evo-harness harness-bench \
  --education-cases ./evals/mastery_fidelity/cases-v1.jsonl \
  --contract-cases ./evals/harness_evolution/reference_contract_cases-v1.jsonl \
  --report-root ./.evo/harness_architecture \
  --save
```

```bash
source .venv/bin/activate
evo-harness harness-evolve \
  --education-cases ./evals/mastery_fidelity/cases-v1.jsonl \
  --train-contract-cases ./evals/harness_evolution/reference_contract_cases-v1.jsonl \
  --holdout-contract-cases ./evals/harness_evolution/reference_contract_cases-v2-holdout.jsonl \
  --rounds 6 \
  --population-size 3 \
  --report-root ./.evo/harness_evolution \
  --save
```
