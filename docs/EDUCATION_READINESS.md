# Education Agent Readiness Assessment

## Position

EvoHarness is not a generic chat wrapper with education examples. It is an
education-specific tutoring control plane focused on preventing illusory
mastery:

- safety can interrupt normal tutoring before teaching continues;
- hint ladders prevent help requests from becoming direct answers;
- misconceptions, mastery and prerequisites are explicit learner state;
- delayed post-tests and transfer tests check learning after “我懂了”;
- retrieved evidence gates answers;
- graph artefacts are reviewed after execution, but completion is not treated
  as learning.

See `docs/PRODUCT_POSITIONING.md` for the business loop and north-star metrics.

The honest boundary is also clear: it is a strong offline/offline-simulated
education agent harness, not yet a school-deployed product with real student
traffic and compliance workflows.

## Education capability matrix

| Capability | Status | Evidence |
|---|---|---|
| Multi-turn intent routing | Done | deterministic router + episode tests |
| Learner profile | Done | atomic profile + append-only memory events |
| Misconception diagnosis | Mostly done | structured records with root cause, signals, remediation and status |
| Mastery representation | Done, limited calibration | BKT posterior plus 30-day decay; parameters are not fitted to real students yet |
| Hint elicitation | Done | five-level ladder with bottom-out negative metric |
| Prerequisite gating | Done | exact prerequisite graph + mastery gate |
| Delayed post-test | Implemented in control plane | scheduler + retention/transfer summaries; no real longitudinal data |
| Quiz difficulty planning | Partial | difficulty_mix is passed to graph, but benchmark difficulty ladder is not yet 30 cases |
| Socratic tutoring | Basic | one-question-per-turn route; needs scored dialogue benchmark |
| Grounded content | Strong | source/hash/line citations, untrusted framing, required/forbidden terms |
| Content safety | Strong | safety route, teacher escalation, forbidden terms, injection guards |
| Process safety | Strong | schema, policy, approval, side-effect levels, idempotency, circuit/loop breakers |
| Output review | Strong | post-execution structure/term/length/misconception checks |
| Teacher semantics | Advisory | six-dimension rubric; not in promotion gate |
| MathTutor task coverage | Partial | seven task labels exist; no complete external scored suite |
| Real learner evidence | Missing | no school/LMS traffic or real longitudinal cohort |
| Minor-student compliance | Missing | retention/export/deletion/consent workflows absent |
| Curriculum alignment | Partial | topic/material mapping exists; no curriculum-standard mapping |

## Process quality added in v0.29

`argument_accuracy` now checks whether filesystem tool calls point at the
case's expected material/output object. This directly detects the earlier
“cells topic read photosynthesis material” failure mode. Graph eval reports and
summaries expose it.

## RAG freshness added in v0.29

`evo-harness rag freshness` compares indexed source hashes against corpus files
and reports changed, missing and unindexed files. This prevents stale teaching
chunks from silently remaining in retrieval.

## RSI prompt policy

Prompt fragments are not yet in the RSI editable surface. The reason is that
there is no held-out MathTutor-style scored set large enough to prove a prompt
patch generalizes. Allowing prompt edits now would risk benchmark overfitting.
The prerequisite is a versioned prompt manifest, replay protocol and held-out
suite.

## Remaining education gaps

1. Mastery Fidelity Benchmark with 30–50 teacher/expert-reviewed cases that
   separate immediate, delayed and transfer outcomes.
2. Direct-answer-leak and bottom-out reporting in the primary benchmark.
3. 30-case easy / medium / hard ladder.
4. Single-variable attribution replays for term contract, count contract and
   cardinality schema.
5. Naive direct-answer tutor comparison, not only naive ReAct.
6. MathTutorBench-style scored cases for all seven tasks.
7. Real longitudinal learner data.
8. Curriculum standard mapping.
9. Run cancellation with side-effect receipts/reversal.
10. Minor-student data governance.

## v0.33 joint pair evidence

The education readiness matrix now has one additional offline probe:
`joint-bench` evaluates bounded Planning / Action / Memory mechanisms together
with a learner-state alignment objective. On the same 30 term-rubric cases, the
matched pair reduces illusory mastery from 56.7% to 10.0%, while policy-only and
harness-only mismatches remain at 56.7% and 80.0%.

This supports construct validity and compatibility, but the readiness boundary is
unchanged: it is not a real-student longitudinal result, not external teacher
review, and not neural policy alignment.
