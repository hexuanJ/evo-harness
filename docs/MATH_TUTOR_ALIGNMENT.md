# MathTutorBench Alignment

v0.25 aligns the education plane with MathTutorBench's separation of solving
ability from pedagogical ability.  The harness now classifies each turn into one
of seven tasks and records the label in `EducationPlan.pedagogy`.

## Seven task labels

| Label | Meaning |
|---|---|
| problem_solving | Solve or explain the academic task |
| socratic_questioning | Guide thinking without giving the answer |
| student_solution_correctness | Judge a learner answer |
| student_mistake_location | Find the first faulty step or premise |
| student_mistake_correction | Repair the misconception |
| hint_quality | Provide a progressive, non-bottoming-out hint |
| pedagogical_feedback | Give learner-state-aware feedback |

## Structured misconception records

A misconception is no longer only a string.  `build_misconception_record` keeps:

- stable `misconception_id`;
- concept;
- learner statement;
- source example;
- root-cause class;
- diagnostic signals;
- remediation actions;
- active/resolved status.

For example, “动物细胞也有细胞壁和叶绿体” maps to
`confuses_plant_and_animal_cells` with contrast-table and structure/function
check remediation.

## Socratic mode

`request_socratic` routes to `socratic_questioning ->
one_question_at_a_time`.  The plan contains exactly one question and explicitly
records `one_question_per_turn: true`.

## BKT calibration

`BayesianKnowledgeTracing.calibrate` performs a dependency-free grid search over
L0, learn, guess and slip parameters.  It reports log likelihood and observation
count.  This is intentionally simple and reproducible; it is not yet calibrated
with real student sequences.

## Delayed post-test

When a learner reports understanding, the concept is scheduled for a delayed
post-test.  After the configured number of turns, submit/progress turns can
route to `retention_transfer_check`.  The result records correctness,
transfer and retained state.
