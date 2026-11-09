# Adaptive Learner Simulator

## Purpose

Static education episodes prove that a known control path works.  The adaptive
simulator adds the next step: after every real graph execution, the synthetic
learner observes the final artefact and evaluation state, then chooses whether
to continue learning, ask for a simpler explanation, report understanding, or
stop in frustration.

This is useful for regression testing the whole tutoring loop, but it is a
synthetic and deterministic learner.  It does not claim to model the
distribution of real students.

## Persona

```python
LearnerPersona(
    learner_id="student-cells-001",
    concept="细胞",
    grade_band="初中生",
    misconception="动物细胞也有细胞壁和叶绿体",
    required_terms=["细胞膜", "细胞核"],
    mastery_target=0.75,
    frustration_after_failures=2,
    max_turns=5,
)
```

## Decision loop

```text
ask explanation
  -> execute RAG explanation graph
  -> hard output review + monitor + optional teacher rubric

if accepted:
  report understanding
    -> execute mastery-check quiz graph
    -> update mastery and misconception memory

if rejected:
  ask simpler explanation
  -> repeat until accepted or frustration threshold

stop reasons:
  mastery_target_reached_and_misconception_resolved
  mastery_check_did_not_confirm_learning
  learner_frustration_after_repeated_failure
  max_turns
```

## Metrics

- `turn_pass_rate`
- `average_monitor_score`
- `teacher_judge_pass_rate`
- `initial_mastery`
- `achieved_mastery`
- `mastery_gain`
- `misconception_resolved`

The simulator only marks the episode passed when the tutor artefacts pass the
hard contracts, mastery reaches the persona target, and the configured
misconception is removed.

The simulator also injects persona terms as `required_output_terms` for every
graph stage.  This prevents a topical mismatch from hiding behind a planner's
self-consistent but wrong `covered_terms`.

## CLI

```bash
evo-harness tutor simulate \
  --learner-id student-cells-sim-001 \
  --concept 细胞 \
  --misconception '动物细胞也有细胞壁和叶绿体' \
  --required-term 细胞膜 \
  --required-term 细胞核 \
  --execute-graph
```

Add `--teacher-judge` to make low teacher-rubric scores block learner
progression.  Reports are written to `--reports-dir`.

## Real smoke

A real cells simulation completed both graph stages:

```text
decision path: ask_explanation -> report_understanding
turn pass rate: 1.0
average monitor score: 0.8475
teacher judge pass rate: 1.0 (no teacher judge call configured)
mastery gain: 0.00 -> 0.75
misconception resolved: true
stop reason: mastery_target_reached_and_misconception_resolved
total tokens: 6,329
topicality: both outputs contained 细胞/细胞膜/细胞核 and neither contained 光合作用
```
