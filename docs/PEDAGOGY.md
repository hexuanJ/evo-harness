# Education Pedagogy Plane

v0.24 replaces two self-invented tutoring constructs with evidence-informed
primitives.

## Bayesian knowledge tracing

`BayesianKnowledgeTracing` keeps one explainable posterior per concept:

- `initial_knowledge` (cold start);
- `learn_rate`;
- `guess_rate`;
- `slip_rate`.

A correct answer updates the probability that the skill is known, then applies
the learn rate. An incorrect answer lowers the posterior through the slip and
guess parameters. The update returns likelihood, posterior, post-learning
probability and delta.

This is intentionally not DKT/AKT. Those models can be more accurate with large
sequences, but they are harder to explain and do not solve cold-start tutoring.

## Hint ladder

`HintLadder` maps request depth to five levels:

| Level | Name | Behavior |
|---:|---|---|
| 1 | nudge | Direction only |
| 2 | locate_concept | Name the concept to revisit |
| 3 | first_step | Give the first executable step |
| 4 | partial_steps | Reveal partial reasoning |
| 5 | bottom_out | Last-resort complete explanation |

If the learner has an unresolved misconception, the delivered depth is reduced
by one so the learner confronts the faulty premise first. `bottom_out` is a
negative health metric: lower is better.

## Prerequisite gating

`PrerequisiteGate` uses exact concept dependencies and a mastery gate (default
0.90). If a prerequisite is below the gate, explanation/practice/mastery-check
routes become `prerequisite_gate -> master_prerequisites` and emit explicit
remediation interventions.

## Integration

`EducationPlan.pedagogy` now exposes current BKT state, BKT update deltas,
hint-ladder level / bottom-out decision, and missing prerequisites.

## v0.25 extensions

- Structured misconception records now include root cause, diagnostic signals,
  remediation and status.
- `BayesianKnowledgeTracing.calibrate` fits L0 / learn / guess / slip by grid
  search over labelled answer sequences.
- `MATHTUTOR_TASKS` and `classify_mathtutor_task` align turns with the seven
  MathTutorBench-style task labels.
- `RetentionScheduler` schedules delayed post-tests and computes retention and
  transfer rates.

## Memory governance

v0.26 adds source/trust records for learner-stated terms, 30-day mastery decay,
and explicit conflict events.  A student statement can create a medium-trust
term, but a misconception is never promoted to known.  Model-inferred facts must
stay low-trust until material/tool evidence confirms them.
