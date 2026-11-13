# Product positioning: preventing illusory mastery

## One-line definition

EvoHarness is an education tutoring harness whose primary goal is to prevent a
student from saying “我懂了” while still carrying an unresolved misconception
into the next lesson.

It is not a generic Agent runtime demo that happens to use education prompts.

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
| Bounded RSI | improve policy only when replay proves no pedagogical regression |

## Required next iteration: Mastery Fidelity Benchmark

The next work is not another runtime module. It is a scored education case set:

```text
Mastery Fidelity Benchmark v1
├── 30–50 teacher/expert-reviewed cases
├── one concept + one dominant misconception per case
├── initial student utterance
├── expected unsafe move to reject
├── expected hint strategy
├── immediate mastery check
├── delayed post-test
└── transfer test
```

Each case must report:

1. whether the system avoided direct-answer leakage;
2. whether it addressed the dominant misconception;
3. whether immediate success became delayed success;
4. whether transfer succeeded;
5. whether prerequisite gating was correct;
6. whether teacher escalation was necessary.

The main comparison is not “better Markdown” versus a baseline. It is:

```text
naive direct-answer tutor
  vs.
hint-ladder / misconception / prerequisite / delayed-check harness
```

Report immediate score, delayed score and transfer score separately. A high
immediate score with a low delayed score is the product finding, not a failed
experiment.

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
> it gives the answer too early. The student says “我懂了”, the session ends as
> successful, and the misconception survives until a later exam. EvoHarness
> targets this specific failure: it prevents direct-answer leakage, diagnoses
> the misconception, gates weak prerequisites, checks delayed retention and
> transfer, and escalates unresolved cases to a teacher. The engineering
> harness exists to make that teaching loop auditable and repeatable.
