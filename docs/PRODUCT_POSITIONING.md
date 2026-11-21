# Product positioning: preventing illusory mastery

## One-line definition

EvoHarness is an education tutoring harness whose primary goal is to prevent a
student from saying “我懂了” while still carrying an unresolved misconception
into the next lesson.

## Business pain point

The most damaging failure in AI-assisted self-study is not a wrong Markdown
section. It is this loop:

```text
student asks for help
-> model gives a direct answer
-> student says “懂了”
-> immediate check passes by recall
-> misconception survives
-> transfer question fails
-> teacher only discovers the gap much later
```

This creates **illusory mastery**: the learner and the system both believe the
concept was learned, but the misconception is still active.

The target scenario is deliberately narrow:

```text
middle-school self-study / homework review
one learner, one concept, one misconception at a time
no classroom live traffic, no real student PII
```

## Product loop

The product is one loop, not a collection of modules:

```text
student request
  -> safety short-circuit if risk is present
  -> prerequisite gate
  -> misconception-first routing
  -> hint ladder instead of direct answer
  -> grounded explanation / practice
  -> immediate mastery check
  -> delayed post-test
  -> transfer test
  -> teacher escalation / case report if unresolved
```

The deterministic contract is:

```text
Graph completed is not “learned”.
“我懂了” is not “learned”.
Only delayed retention and transfer evidence can support mastery.
```

## North-star metrics

The primary metric is:

```text
delayed_mastery_rate =
  cases passing delayed transfer check
  / cases that reported understanding
```

Supporting outcome metrics:

| Metric | Meaning | Direction |
|---|---|---|
| unsafe direct-answer leak rate | help request receives a full answer too early | lower is better, target 0 |
| bottom-out rate | tutoring reached level-5 direct explanation | lower is better |
| immediate misconception resolution rate | misconception marked resolved after guided correction | higher is better |
| misconception recurrence rate | “resolved” misconception returns in delayed/transfer test | lower is better |
| delayed retention pass rate | learner still passes after simulated delay | higher is better |
| transfer pass rate | learner passes a changed question type | higher is better |
| premature progress rate | new topic unlocked while prerequisite is weak | lower is better |
| teacher escalation precision | escalation cases truly need teacher attention | higher is better |

Reliability metrics such as `pass@k`, `pass^k`, consistency, tool errors, token
variance and cost are supporting engineering metrics. They must not be presented
as proof that learning happened.

## Quantified result: Mastery Fidelity Benchmark v1

The first experiment does not try to prove that the system is universally
effective. It first shows that the problem exists, then measures the intervention
and its tradeoff.

Definition:

```text
illusory mastery =
  immediate check passes
  AND (delayed check fails OR transfer check fails)
```

The current v1 benchmark has 30 expert-authored, textbook-derived cases. It uses
term-rubric learner evidence; it is not real-student longitudinal data and has
not yet been reviewed by an external in-service teacher. Therefore the result is
an offline construct-validity experiment, not a learning-science claim.

| Arm | Unsafe direct answer | Immediate | Delayed | Transfer | Illusory mastery | True mastery |
|---|---:|---:|---:|---:|---:|---:|
| Direct answer | 100.0% | 90.0% | 40.0% | 33.3% | **56.7%** | 33.3% |
| Guided harness | 0.0% | **80.0%** | 73.3% | 70.0% | **10.0%** | 70.0% |
| Harness − direct answer | −100.0 pt | **−10.0 pt** | +33.3 pt | +36.7 pt | **−46.7 pt** | +36.7 pt |

The important finding is not merely the improvement. The guided harness
deliberately gives up 10 immediate points to reduce illusory mastery by 46.7
points. That is the teaching tradeoff: less answer-copying now, more transfer
later.

### Compatibility result: harness-policy joint evolution

v0.33 adds a HarnessForge-inspired declarative probe for the same question at
system level. A candidate is a pair: bounded `Planning / Action / Memory`
mechanisms plus a bounded learner-state alignment objective. It is not neural
policy training.

| Pair | Illusory mastery | True mastery | Alignment coverage |
|---|---:|---:|---:|
| baseline harness + immediate objective | 56.7% | 33.3% | 100% |
| baseline harness + retention objective | 56.7% | 33.3% | 0% |
| evolved harness + immediate objective | 80.0% | 0.0% | 0% |
| evolved harness + retention objective | **10.0%** | **70.0%** | 100% |

This matrix is the business-level compatibility check: adding a delayed/transfer
objective alone does nothing; adding teaching mechanisms while still optimizing
for immediate recall actually makes the measured failure worse. The matched pair
is required to convert the objective into delayed retention and transfer.

Each case also emits a teacher-facing recommendation, such as:

```json
{
  "concept": "光合作用",
  "misconception": "光合作用只需要光",
  "immediate": true,
  "delayed": false,
  "transfer": false,
  "flags": ["suspected_illusory_mastery", "retention_gap", "transfer_gap"],
  "recommendation": "出现保持缺口；重讲原始误解并安排下一次延迟复测。"
}
```

## Why existing mechanisms exist

| Capability | Business reason |
|---|---|
| SafetyGate | vulnerable student input must leave tutoring before normal routing |
| Hint ladder | prevent the model from turning help requests into direct answers |
| Structured misconception records | make the hidden obstacle explicit and auditable |
| BKT mastery + decay | distinguish temporary recall from stable understanding |
| Prerequisite gate | stop premature progress when the foundation is weak |
| Delayed post-test / transfer | test learning after “我懂了” |
| Teacher rubric | provide bounded semantic review, not an arbitrary LLM score |
| RAG evidence gate + freshness | prevent teaching from stale or ungrounded material |
| Hard output review | reject structurally complete but pedagogically empty output |
| Reliability / pass^k | ensure the same teaching loop works repeatedly, not once |
| Bounded RSI and joint pair replay | improve only when replay proves no pedagogical regression and the policy has an executable harness pathway |

## Next iteration: external calibration, not another module

Mastery Fidelity Benchmark v1 proves that the construct can be measured. The
next evidence upgrade is not another runtime feature:

1. ask one in-service teacher to review 10 cases;
2. record adopt / modify / reject decisions;
3. add agreement statistics and revised labels;
4. replace hand-authored learner evidence with replayed tutoring transcripts;
5. report cost per completed tutoring case and teacher review time;
6. add failure-mode analysis for cases where the harness still produces
   illusory mastery.

No “教师审核” claim should be made until those reviews are recorded.

## Known failure modes

The current approach does not work when:

1. the task has no right/wrong conception, such as open-ended essay coaching;
2. the misconception is outside the authored rubric;
3. delayed evidence is only simulated by rubric stages instead of a real 3–7 day
   interval;
4. the learner deliberately answers randomly;
5. prerequisite and misconception taxonomies do not match the curriculum.

These limits are explicitly part of the product boundary.

## Explicit non-goals

Do not add these now:

1. student community / social feed;
2. full LMS integration;
3. real minor-student data collection;
4. automatic grading of real coursework;
5. broad curriculum-authoring suite;
6. generic multi-agent orchestration;
7. another RAG reranker before evidence shows retrieval is the bottleneck;
8. more runtime modules before the mastery outcome benchmark exists.

Real student deployment is blocked by school cooperation, guardian consent,
data minimization, retention/deletion and teacher permission boundaries. The
project should not pretend to have real longitudinal learner evidence.

## Interview narrative

> AI tutoring often fails not because it cannot generate an answer, but because
> it gives the answer too early. In the 30-case offline benchmark, a
> direct-answer arm had a 56.7% illusory-mastery rate. The guided harness reduced
> it to 10%; the cost was a 10-point drop in immediate performance. The system
> prevents direct-answer leakage, diagnoses the misconception, gates weak
> prerequisites, checks delayed retention and transfer, and emits a teacher
> action. The engineering harness exists so that this teaching conclusion can be
> reproduced and audited.
