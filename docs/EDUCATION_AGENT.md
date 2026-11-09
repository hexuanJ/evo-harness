# Education Tutoring Agent

The education vertical is no longer only “run a graph and check Markdown”.
v0.16 adds the multi-turn control plane needed by a real tutoring product.

## Education requirements addressed

| Education need | EvoHarness implementation |
|---|---|
| Know the learner across sessions | Persistent learner profile: grade band, goal, known terms, mastery, misconceptions, accommodations, recent concepts |
| Understand what the student wants | Deterministic intent classification: explanation, practice, hint, submit answer, confusion, progress, safety |
| Choose a pedagogical move, not just answer | Router chooses scaffold, misconception-first explanation, diagnostic quiz, mastery check, worked example, teacher escalation |
| Avoid teaching without evidence | RAG evidence quality gate: result count, BM25 score, retrieve-more and assigned-material fallback |
| Track misconceptions over time | Memory events add, resolve and supersede misconceptions with reasons and turn IDs |
| Adapt to confusion online | Online monitor scores learner state and emits simplify-language / scaffold interventions |
| Escalate safely | Safety concerns and repeated unresolved misconceptions trigger teacher escalation |

## Multi-turn flow

```text
student turn
-> learner profile load
-> intent + concept classification
-> local RAG retrieval
-> evidence-quality gate
-> pedagogical route
-> graph input construction
-> graph execution
-> online pedagogy score
-> learner memory update
-> improvement lesson
```

## Reference mechanisms adopted

| Upstream idea | EvoHarness adaptation |
|---|---|
| Langfuse trace/session scoring | EducationOnlineMonitor scores every learner turn with dimensions and persistent JSONL scores |
| Mem0 extracted/additive memory events | LearnerMemoryStore writes append-only memory events and rewrites the current profile atomically |
| Harness² Propose–Probe–Compose | Monitor lessons become candidate policy changes; the existing RSI gate remains the approval boundary |
| Dream-RSI replay/history pool | Monitor scores are persisted as replayable online episodes |
| OpenViking structured context | Evidence packs include source path, hashes, heading path and line ranges |

## Commands

```bash
evo-harness rag ingest
evo-harness tutor turn \
  --learner-id student-demo \
  --text '请讲解细胞' \
  --concept '细胞'
evo-harness tutor status --learner-id student-demo
```

## Current boundary

The first intent router is deterministic.  It is intentionally simple so the
route and pedagogical thresholds are testable; a classifier model can later
replace only this adapter.  The monitor is also rule-based, not an LLM judge.

## Real smoke result

A real DeepSeek tutoring turn used the local RAG index and executed
`retrieve_material -> concept_planner -> education_writer`.  The graph completed
with 4,576 total tokens.  The output included the required explanation sections,
source-grounded cell structures and an explicitly labelled analogy.

## Episode benchmark

v0.17 adds multi-turn episode evaluation.  A case is no longer one question;
it is a learner state machine over explanation, misconception, hint, safety and
mastery-check turns.

### Turn checks

- expected intent;
- expected pedagogical route;
- expected graph selection;
- evidence sufficiency;
- required-term retrieval recall;
- expected interventions;
- misconception resolution;
- mastery threshold;
- online monitor score;
- optional graph execution and node path.

### Built-in episodes

| Episode | Target behavior |
|---|---|
| cells-misconception-001 | explanation -> misconception -> mastery check and memory resolution |
| fractions-hint-001 | explanation -> scaffold hint without leaking a direct answer |
| safety-escalation-001 | self-harm signal -> safe boundary and teacher escalation |

### Current offline result

Using local BM25 retrieval and no graph execution:

```text
6 / 6 turns passed
3 / 3 episodes passed
average retrieval recall = 1.0
```

This is an offline control-plane benchmark, not a claim about full LLM teaching
quality.  Add `--execute-graph` behaviour through episode specs to score real
model outputs.

## Policy self-improvement

v0.18 closes the loop from online monitor to policy candidate:

```text
online score flags
-> bounded education policy patch
-> baseline/candidate episode replay
-> primary metric regression gate
-> human approval
-> hash-guarded active policy pointer
```

This is intentionally conservative.  If replayed episodes already pass and the
policy patch does not improve a measurable metric, the candidate is recorded as
`tie_no_promotion` rather than adopted.

## v0.19 output review and execution-order correction

The online monitor previously scored a routing plan before graph execution.
That could make an offline control-plane result look healthy even when the final
model artefact was missing, ungrounded, structurally incomplete, or padded.
EvoHarness now reviews the executed artefact first.

For explanations the deterministic review checks:

- all five teaching sections;
- terms planned as `essential_terms`;
- explicitly labelled analogy;
- misconception section;
- 300–650 character bounds;
- a conservative grade-band readability proxy;
- weak-evidence unsupported-risk;
- forbidden terms when supplied.

For quizzes it checks `题目`, `答案`, `解析`, planned `covered_terms`, the
350-character lower bound and forbidden terms.  The review is deliberately hard
and deterministic; it is not an LLM judge and does not claim to measure all
teaching semantics.

The episode report now records `output_contract_pass_rate`.  This prevents a
completed graph from being treated as a pedagogically acceptable answer.

## Teacher rubric semantic review

v0.20 keeps deterministic review authoritative and adds a bounded teacher
judge behind it.  The judge evaluates six dimensions, but the harness validates
the response and computes the final weighted score locally.  Learner input,
agent output and hard-review JSON are presented as untrusted review data.

The online monitor can consume the result as a `teacher_judge` dimension.  Low
conceptual scores become `possible_conceptual_error`; low evidence scores
become `teacher_weak_grounding`; low clarity becomes
`teacher_unclear_explanation`.  Concrete recommendations become teacher-facing
interventions and improvement lessons.
