# Education Policy RSI

Education RSI is not recursive source-code editing.  It is a bounded replay loop
for pedagogical thresholds.

## Surface

Only these policy fields may change:

```text
retrieval_top_k
min_evidence_count
min_evidence_score
low_mastery
proficient_mastery
max_hint_depth
max_unresolved_misconceptions
frustration_escalation
```

A candidate cannot change prompts, graph structure, tools or source code.

## Lifecycle

```text
online monitor flags
-> aggregate recurring weak-evidence / confusion signals
-> derive bounded EducationPolicy patch
-> replay the same episode specs under baseline and candidate policies
-> compare primary quality metrics
-> reject any regression
-> human approval
-> hash-guarded active policy pointer
```

## Candidate derivation

Current online signals produce bounded changes:

| Signal | Candidate effect |
|---|---|
| `weak_evidence` | increase retrieval budget, raise minimum evidence count, normalize an unrealistic evidence-score gate |
| `learner_confusion` | increase scaffold threshold and hint depth |

The candidate is rejected if there is no safe patch.

## Replay gate

The same episode specs run twice:

```text
baseline policy
candidate policy
```

Primary metrics include:

```text
episode_pass_rate
turn_pass_rate
intent_accuracy
route_accuracy
evidence_sufficiency
average_retrieval_recall
misconception_state_accuracy
graph_execution_success
```

Any regression rejects the candidate.  Ties are also not promoted.  A candidate
must show explicit improvement before human approval.

## Commands

```bash
evo-harness education-rsi propose \
  --monitor-root ./workspace/.evo/education_monitor

evo-harness education-rsi replay <candidate_id> \
  'evals/education_episodes/*.json'

evo-harness education-rsi status
evo-harness education-rsi approve <candidate_id> \
  --approver alice \
  --reason 'replay shows no regression and improves evidence handling' \
  --confirm

evo-harness education-rsi active-policy
```

Use an approved policy:

```bash
evo-harness tutor turn \
  --learner-id student-demo \
  --text '请讲解细胞' \
  --use-active-education-policy \
  --education-rsi-root ./.evo/education_rsi
```

## Joint pair evolution layer

v0.33 adds a separate declarative benchmark for candidates beyond numeric policy
thresholds:

```text
HarnessSpec(Planning, Action, Memory)
+ PolicySpec(learner-state alignment)
```

The bounded values, compatibility matrix and result are documented in
[`JOINT_EVOLUTION.md`](JOINT_EVOLUTION.md). This layer is deliberately offline
and read-only: it evaluates whether a policy objective has an executable harness
pathway. It does not edit prompts, graph code, tools, rubrics, cases or
evaluators, and it does not claim neural policy alignment.

## Harness-only evolution layer

v0.34 narrows the production RSI direction: **evolve the harness architecture,
not a paired policy objective.**  The v0.33 joint-pair benchmark remains an
offline construct-validity probe, but the current mainline is a smaller bounded
surface:

```text
HarnessSpec(Planning, Action, Memory)
```

The benchmark keeps the 30 education mastery cases as primary and adds 18 local
reference-inspired reliability probes for multi-hop tool, API and retrieval
contracts.  Fault attribution proposes one bounded architecture patch at a time;
the evaluator, cases, prompts, graph source and rubrics remain immutable.  The
result and honest boundary are documented in
[`HARNESS_EVOLUTION.md`](HARNESS_EVOLUTION.md).  This is capability-contract
replay, not co-evolution, LoRA/SFT/RL, an official public-benchmark run, or a
production promotion.
