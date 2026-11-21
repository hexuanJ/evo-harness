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
2. **Reference-inspired reliability probes:** 18 immutable offline cases split
   into `toolhop_like` (6), `api_bank_like` (6) and `searchqa_like` (6).
   They check multi-hop planning, schema preflight, loop control, evidence
   grounding and provenance memory.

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

## Boundary

1. This is a deterministic architecture-contract replay, not a live model run.
2. The reference probes are HarnessForge-inspired, not official public datasets.
3. Education results remain expert-authored rubric simulation, not real-student
   longitudinal evidence and not externally teacher-reviewed.
4. This is not co-evolution with a neural policy and is not a HarnessForge
   reproduction.
5. `full_architecture` is a benchmark-selected declarative candidate, not yet an
   approved live tutoring graph configuration.

## Command

```bash
source .venv/bin/activate
evo-harness harness-bench \
  --education-cases ./evals/mastery_fidelity/cases-v1.jsonl \
  --contract-cases ./evals/harness_evolution/reference_contract_cases-v1.jsonl \
  --report-root ./.evo/harness_architecture \
  --save
```
