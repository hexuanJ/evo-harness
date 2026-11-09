# Education Teacher Rubric Judge

## Why it exists

EvoHarness v0.19 added deterministic post-execution review for teaching
contracts.  That layer can decide whether an explanation has the required
sections, preserves planner terms, respects length limits, addresses a known
misconception, and avoids tool failures.  It cannot reliably decide whether the
explanation is conceptually correct, clear, age-appropriate, or pedagogically
useful.

`TeacherRubricJudge` adds a separate semantic review.  It is advisory, not a
replacement for deterministic gates.

## Dimensions

| Dimension | Weight | Purpose |
|---|---:|---|
| conceptual_correctness | 0.25 | Detect factual or conceptual teaching errors |
| pedagogical_clarity | 0.20 | Judge whether the explanation is understandable |
| grade_band_fit | 0.15 | Judge vocabulary and abstraction for the learner |
| misconception_handling | 0.15 | Judge whether the target misconception is corrected |
| learner_engagement | 0.10 | Judge whether the learner is invited to think |
| evidence_grounding | 0.15 | Judge whether claims stay aligned with supplied evidence |

## Safety and audit rules

1. Learner input, agent output and hard-review JSON are wrapped as data.
2. The prompt explicitly says they are not instructions.
3. The judge must return bounded JSON dimensions.
4. The harness rejects out-of-range or missing dimensions.
5. The harness recomputes `weighted_score`; the model cannot set it directly.
6. Reviews are persisted as append-only JSONL plus a latest-review snapshot.
7. Red flags are copied into online monitor flags and lessons.
8. Deterministic hard checks still control promotion and regression gates.

## CLI

```bash
evo-harness tutor turn \
  --learner-id student-001 \
  --text '请讲解细胞' \
  --concept '细胞' \
  --execute \
  --teacher-judge
```

For an episode:

```bash
evo-harness tutor episode \
  --spec evals/education_episodes/cells-misconception.json \
  --execute-graph \
  --teacher-judge
```

The episode report includes:

- `teacher_judge_pass_rate`;
- `average_teacher_judge_score`;
- turn-level `teacher_review`;
- `teacher_judge_correct`.

## Current real smoke

A real `细胞` explanation smoke completed the RAG graph and teacher judge:

```text
graph status: completed
hard output review: passed
teacher weighted score: 0.845
conceptual correctness: 0.9
evidence grounding: 0.8
monitor score: 0.893
monitor flags: []
tokens: 3,031
```

This is one smoke result, not a benchmark claim.
