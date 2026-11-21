# Joint Harness-Policy Evolution

v0.33 upgrades the bounded RSI story from “tune five policy thresholds” to
“evaluate a coupled harness-policy pair” before any candidate can be selected.

This is directly inspired by HarnessForge, but it is an education-specific,
declarative adaptation:

```text
JointPair =
  HarnessSpec(Planning, Action, Memory)
  + PolicySpec(learner-state alignment)
```

It is **not** a reproduction of HarnessForge’s LoRA/SFT/RL policy training. There
is no neural adapter, no gradient update and no claim about training a stronger
general policy. The evolved policy is a bounded alignment objective that must be
executable through the paired Planning / Action / Memory mechanisms.

## Candidate surface

| Module | Allowed bounded values |
|---|---|
| Planning | `flat_answer`, `misconception_first`, `prerequisite_gate`, `delayed_check`, `task_decomposition` |
| Action | `direct_answer`, `grounded_evidence`, `hint_ladder`, `schema_preflight`, `loop_guard` |
| Memory | `none`, `provenance_terms`, `mastery_decay`, `teacher_case_report` |
| Policy alignment | `immediate_only`, `misconception_aware`, `provenance_aware`, `delayed_transfer` |

Candidate validation rejects unknown mechanisms, contradictory execution paths,
`none` plus concrete memory modes, and `immediate_only` plus delayed/transfer
objectives. The benchmark cases, rubrics, evaluator, prompts and source code are
immutable.

v0.34 shares this bounded surface for the separate harness-only benchmark.  The
canonical v0.33 compatibility matrix below still uses only the original
education-only mechanisms and therefore remains unchanged.

## Minimal compatibility probe

The benchmark evaluates four canonical pairs:

```text
baseline x immediate objective
baseline x delayed/transfer objective
evolved harness x immediate objective
evolved harness x delayed/transfer objective
```

This is the local analogue of HarnessForge’s compatibility-gap experiment: a
mechanism only helps when the paired side can expose and rehearse the required
pathway.

## v1 result on 30 mastery-fidelity cases

Definition:

```text
illusory mastery =
  immediate pass AND (delayed fail OR transfer fail)
```

| Pair | Unsafe direct | Immediate | Delayed | Transfer | Illusory mastery | True mastery | Coverage |
|---|---:|---:|---:|---:|---:|---:|---:|
| baseline direct | 100.0% | 90.0% | 40.0% | 33.3% | **56.7%** | 33.3% | 100% |
| policy-only | 100.0% | 90.0% | 40.0% | 33.3% | **56.7%** | 33.3% | 0% |
| harness-only | 0.0% | 80.0% | 0.0% | 0.0% | **80.0%** | 0.0% | 0% |
| matched pair | 0.0% | 80.0% | 73.3% | 70.0% | **10.0%** | 70.0% | 100% |

The matched pair reduces illusory mastery by **46.7 points**. It also preserves
the deliberate teaching tradeoff: immediate pass falls from 90% to 80%, while
delayed pass rises 33.3 points and transfer pass rises 36.7 points.

The baseline fault attribution on the same trace is:

| Baseline fault | Rate | Owner |
|---|---:|---|
| direct-answer leak | 100.0% | Action |
| transfer variant missing | 66.7% | Planning |
| delayed retention state missing | 60.0% | Memory |
| immediate decomposition missing | 10.0% | Planning |

## Honest boundary

1. This is an offline expert-authored term-rubric replay, not a real-student
   longitudinal study.
2. This is not teacher-reviewed data and has no inter-annotator agreement yet.
3. This is not LoRA/SFT/RL policy alignment; `PolicySpec` is a declarative
   objective.
4. The current evolved harness is not yet wired into the live tutoring graph as
   an approved production policy.
5. The matched-pair result shows construct validity and compatibility, not
   classroom efficacy.

## Commands

```bash
source .venv/bin/activate
evo-harness joint-bench \
  --cases ./evals/mastery_fidelity/cases-v1.jsonl \
  --report-root ./.evo/joint_evolution \
  --save
```
