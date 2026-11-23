# Project status

## Done

- EvoHarness v0 source initialized on system disk.
- Python environment installed.
- 2/2 smoke tests pass.
- CLI installed and verified.
- Event-sourced agent loop implemented.
- Workspace confinement and HTTP allowlist implemented.
- Reference repositories downloaded or snapshotted.
- Large artifact directories created on data disks.

## Pending

- crewAI source snapshot is postponed because GitHub transfer repeatedly failed.
- First real model run requires `OPENAI_API_KEY`.
- Next implementation increment: graph runner, reflection layer, skill patch proposal.

## Commands

```bash
cd /home/xhjia/agent-harness-lab/evo-harness
source .venv/bin/activate
pytest -q
evo-harness --help
bash scripts/verify_repos.sh
python3 scripts/check_env.py
```

## Runtime smoke test

- Provider connectivity: passed with DeepSeek `/v1/models`.
- Plain model call: passed.
- Full tool loop: passed.
  - `fs_read`
  - `list_workspace`
  - `fs_write`
  - post-write verification
- Default model configured as `deepseek-flash`.
- Complex reasoning can switch to `deepseek-v4-pro`.

## v0.2 Skill Layer

- Added education as the first business anchor.
- Added `Skill` and `SkillRegistry`.
- Added versioned skill manifests.
- Added input schema validation for required fields, types, enums, ranges, and lengths.
- Added `evo-harness skills list/show`.
- Added `--skill` and repeatable `--input` to `run`.
- Added education skills:
  - `edu.explain-concept`
  - `edu.generate-quiz`
- Real model runs passed for both skills.
- Quiz output correctly stayed under `workspace/output`.
- Tests increased from 2 to 7.

## v0.3 Eval Layer

- Added `EvalCase`, `EvalRunner`, and JSON/Markdown reports.
- Added hard verifiers for:
  - completed run;
  - no `max_steps` failure;
  - required material read;
  - required tools;
  - required sections;
  - output file existence;
  - no write outside `workspace/output`;
  - no tool errors;
  - minimum answer length.
- Added CLI commands:
  - `evo-harness eval run`;
  - `evo-harness eval report`.
- Added education eval cases:
  - 3 cases for `edu.explain-concept`;
  - 2 cases for `edu.generate-quiz`.
- Skill-load and input-validation errors now produce auditable eval reports.
- Tests increased from 7 to 12.

## v0.4 Benchmark Layer

- Added deterministic HotpotQA Distractor benchmark runner.
- Added official normalized EM and token-F1 metrics.
- Added direct/no-tool and EvoHarness agent 对照模式。
- Added isolated per-question benchmark workspaces.
- Added benchmark report, report query, and report comparison CLI.
- Added evidence-read, answer-format, completion, tool-error, max-step, and latency metrics.
- Fixed model temperature at 0 for benchmark reproducibility.
- Added a 30-sample v0.4 baseline:
  - direct EM/F1: 0.5333 / 0.5989;
  - EvoHarness EM/F1: 0.6333 / 0.7865;
  - valid format: 0.7333 vs 1.0000;
  - no direct-correct case was made wrong by EvoHarness;
  - 3 additional direct-wrong cases were answered correctly.
- Tests increased from 13 to 17.

## v0.4.1 Evidence Selector

- Added the general `select_evidence` tool.
- Added lexical evidence ranking for benchmark-style JSON context files.
- Agent mode now selects relevant passages before reasoning.
- 30-sample comparison after the architecture change:
  - EM remained 0.6333;
  - F1 increased from 0.7865 to 0.7886;
  - evidence selection succeeded on 30/30 cases;
  - only 2/30 cases still read the full context file.
- Tests increased from 17 to 18.

## v0.5 Graph Runner

- Added explicit Graph Runner for business workflows.
- Added `GraphDefinition`, `GraphNode`, `GraphState`, and `GraphRunResult`.
- Added tool nodes and LLM nodes.
- Added per-node scoped ToolRegistry.
- Added per-node Policy, including output-write gating.
- Added structured output extraction and schema validation for LLM nodes.
- Added GraphCheckpointStore and per-node checkpoint persistence.
- Added graph-scoped JSONL events:
  - `graph.started`;
  - `graph.node.started`;
  - `graph.tool.started/finished`;
  - `graph.llm.started/finished`;
  - `graph.node.completed`;
  - `graph.completed`.
- Added nested AgentLoop lifecycle events using `graph.agent.*`.
- Added built-in education graph:
  - `read_material -> concept_planner -> education_writer`.
- Added CLI:
  - `evo-harness graph list`;
  - `evo-harness graph show`;
  - `evo-harness graph run`.
- Real education graph run passed with material reading, JSON planning, and Markdown writing.
- Tests increased from 18 to 22.

## v0.6 Graph Eval and Quiz Workflow

- Added `GraphEvalRunner`, graph eval cases, JSON/Markdown reports, and report lookup.
- Added graph-level hard verifiers for execution path, material grounding, structured node output,
  list cardinality, required sections, safe writes, and output-file existence.
- Added `edu.generate-quiz.graph`:
  - `read_material -> quiz_planner -> quiz_writer -> write_quiz`;
  - quiz output is persisted only through node-level policy-gated `fs_write`.
- Added two quiz graph eval cases and three explanation graph eval cases.
- Added LLM node retries for transient or malformed structured-output failures.
- Added `--offset` to graph eval CLI.
- Real education graph eval result:
  - explanation graph: 3/3 passed;
  - quiz graph: 2/2 passed.
- Tests increased from 22 to 26.

## v0.6 SQuAD Benchmark

- Added SQuAD validation benchmark runner.
- Added deterministic hash-based sampling for broader article coverage.
- Added isolated evidence workspace and direct/no-evidence baseline.
- Added 50-sample baseline:
  - direct EM/F1: 0.2200 / 0.3246;
  - EvoHarness EM/F1: 0.6600 / 0.8504;
  - valid format: 0.9600 vs 1.0000;
  - 23 direct-wrong cases became correct;
  - only 1 direct-correct case regressed.
- Tests increased from 26 to 28.

## v0.7 Graph Resume and Failure Taxonomy

- Refactored GraphRunner into shared execution core for run and resume.
- Checkpoints now persist completed node order.
- Failed checkpoints exclude the failed node from completed nodes.
- Added `GraphRunner.resume`.
- Added `graph.resumed` trace event.
- Added `GraphRunner.failure_type` classification.
- Added graph diagnostics module and CLI:
  - `evo-harness graph doctor --run-id <run_id> --save`.
- Added failure taxonomy for material, JSON, schema, policy, template, tool, model,
  max-step, graph-loop, and input failures.
- Real resume drill passed:
  - graph failed on missing material;
  - doctor classified `material_not_found`;
  - material was added;
  - graph resumed from `read_material` and completed.
- Education graph regression:
  - explanation graph 3/3 passed;
  - quiz graph 2/2 passed.
- Tests increased from 28 to 30.

## v0.7 SQuAD Regression

- Re-ran the first 30 deterministic SQuAD samples after GraphRunner refactor.
- EvoHarness agent result:
  - EM/F1: 0.7667 / 0.8824;
  - completion, evidence reading, and valid format: 30/30;
  - tool errors and max-step failures: 0.
- Same-ID direct subset EM/F1: 0.2000 / 0.2911.
- Delta EM/F1: +0.5667 / +0.5913.

## v0.8 Conditional Routing and Eval Summary

- Added deterministic `verifier` graph nodes.
- Added node-level checks for:
  - `exists`;
  - `equals` / `not_equals`;
  - `contains` / `not_contains`;
  - `len_equals` / `len_gte` / `len_lte`;
  - `regex`.
- Added conditional routing via `route_output_path` and `routes`.
- Added protection through the existing `max_node_executions` loop guard.
- Added Graph Eval Summary aggregation:
  - case pass rate;
  - check pass rate;
  - per-verifier pass/fail statistics;
  - failure details;
  - average durations;
  - saved JSON/Markdown reports.
- Added CLI:
  - `evo-harness graph eval summary`.
- Added tests for verifier checks, conditional pass/fail routing, invalid routes,
  eval report aggregation, filtering, and summary persistence.
- Tests increased from 30 to 34.

## v0.8 Regression Checks

- Education graph regression:
  - explanation graph 1/1 passed;
  - quiz graph 1/1 passed.
- SQuAD 10-sample smoke regression:
  - EvoHarness EM/F1: 1.0000 / 1.0000;
  - same-ID direct subset EM/F1: 0.2000 / 0.3000;
  - completion, evidence reading, valid format: 10/10;
  - tool errors and max-step failures: 0.

## v0.9 Production Execution Gate

- Added a deliberately small JSON Schema validator:
  - object/string/integer/number/boolean/array/null;
  - required, enum, const, bounds, lengths, item cardinality and
    `additionalProperties`;
  - explicit rejection of Python `bool` as JSON `integer/number`.
- Added `ToolExecutor` as the single execution boundary:
  - schema validation before handler execution;
  - per-tool timeout;
  - bounded exception retries;
  - duration and attempt metrics;
  - recursive secret redaction for arguments and errors.
- Wired the same executor into both `AgentLoop` and `GraphRunner`.
- Added token usage capture for OpenAI-compatible providers:
  - `model.usage` events;
  - cumulative `AgentRunResult.total_usage`;
  - cumulative `GraphRunResult.total_usage`.
- Added token budget as a real gate:
  - `Policy.max_total_tokens`;
  - no next model request after exhaustion;
  - `*.stopped.token_budget` event.
- Added deterministic `ContextManager`:
  - `Policy.max_context_chars`;
  - bounded old tool observations;
  - preservation of assistant/tool message pairing;
  - `context.compacted` event.
- Added tool danger levels and stricter default tool contracts.
- Added failure classes `tool_argument_validation` and `tool_timeout`.
- Added 11 tests covering schema, executor, compaction, usage and budget.
- Tests increased from 34 to 46.

## v0.9 Regression Checks

- Education explanation graph eval: 1/1 passed, 11/11 checks.
- Education quiz graph eval: 1/1 passed, 12/12 checks.
- SQuAD 10-case smoke: EvoHarness EM/F1 1.0000 / 1.0000.
- HotpotQA all-hard 10-case smoke: EvoHarness EM/F1 0.5000 / 0.7286;
  10/10 selected evidence, 0 tool errors.

## v0.10 Approval, Guard and Cost Ledger

- Added a pluggable approval plane:
  - `ApprovalProvider`, `StaticApprovalProvider`, `CallbackApprovalProvider`;
  - `ConsoleApprovalProvider` for local CLI;
  - deny-by-default when approval is required but no provider is configured;
  - approval checks happen before handler execution;
  - requests carry redacted arguments only;
  - `tool.call.approval.approved/denied` and graph equivalents are traced.
- Added policy-driven approval by `danger_level`.
- Added `ContentGuard` and untrusted-data framing:
  - deterministic delimiters and SHA-256 content digest;
  - lexical prompt-injection flags for English and Chinese patterns;
  - marker/tag escaping;
  - coverage for `fs_read`, `http_get`, and `select_evidence`;
  - `tool.call.untrusted.wrapped/flagged` events.
- Added graph provenance without corrupting deterministic state:
  - `GraphState.untrusted_paths`;
  - graph state remains raw for checkpoints and verifiers;
  - LLM task templates receive guarded model context;
  - `graph.tool.untrusted.marked/flagged` events.
- Added configurable cost estimation:
  - `CostCalculator` supports exact and longest-prefix model pricing;
  - unknown price reports `pricing_known=false` instead of inventing a price;
  - `AgentRunResult.total_cost` and `GraphRunResult.total_cost`;
  - cost fields in `model.usage`;
  - cost/token aggregate in `graph.completed`;
  - graph eval report records usage, cost, guard and approval counters.
- Added CLI approval flags for `run`, `graph run`, and `graph resume`.
- Made quiz writer prompt length requirement explicit after a real eval failure
  at 348/350 characters; rerun passed.
- Tests increased from 46 to 60.

## v0.10 Regression Checks

- Unit/regression tests: 60 passed.
- Education explanation graph eval: 1/1 passed, 11/11 checks.
- Education quiz graph eval: 1/1 passed, 12/12 checks.
- SQuAD 10-case smoke: EvoHarness EM/F1 1.0000 / 1.0000.
- HotpotQA all-hard 10-case smoke: EvoHarness EM/F1 0.5000 / 0.7286;
  10/10 selected evidence, 0 tool errors.
- SQuAD trace: 10/10 evidence reads marked untrusted.
- HotpotQA trace: 12 untrusted guard events, 0 injection flags.

## v0.11 Model Routing and Price Config

- Added versioned model routing config:
  - schema `version: 1`;
  - default route;
  - named roles;
  - model, temperature and `max_completion_tokens`;
  - strict config validation.
- Added `ModelRouter` and isolated model instances per GraphNode.
- Added `GraphNode.model_role`; non-LLM nodes reject the field.
- Education graphs now use logical roles:
  - `planner`: structured planning nodes;
  - `writer`: final education writing nodes.
- Unknown model roles fail before graph side effects.
- Added routing source and resolved model/temperature to `graph.llm.started`.
- Added `GraphRunResult.node_models`, `node_usage`, and `node_cost`.
- Added versioned cost config loader:
  - exact and prefix prices;
  - currency validation;
  - `price_source`;
  - `cost_config_version`.
- Added CLI flags:
  - `graph run --model-routing/--cost-config`;
  - `graph resume --model-routing/--cost-config`;
  - `graph eval run --model-routing/--cost-config`.
- Added GraphEvalReport and summary aggregation:
  - per-node models, usage and cost;
  - model-level request/token totals;
  - guard and approval counters.
- Eval-driven prompt correction:
  - routed explanation graph first failed at 297/300 chars;
  - writer prompt now explicitly requires >=300 grounded chars;
  - next routed run passed.
- Tests increased from 60 to 67.

## v0.11 Regression Checks

- Unit/regression tests: 67 passed.
- Routed education explanation graph eval: 1/1 passed, 11/11 checks.
- Routed education quiz graph eval: 1/1 passed, 12/12 checks.
- Routed node models observed:
  - planner: `deepseek-v4-pro`;
  - writer: `deepseek-flash`.
- Config examples intentionally use zero placeholders, not live prices.

## v0.12 Routing A/B and Improvement Loop

- Added `RoutingVariant`, `RoutingExperiment`, paired case comparison and
  conservative experiment decisions.
- Added isolated experiment workspaces:
  - inputs are cloned per variant/case;
  - stale `output/`, `.evo/` and caches are excluded;
  - each variant writes its own eval reports.
- Added JSON/Markdown experiment persistence.
- Added CLI:
  - `evo-harness graph eval routing-ab`.
- Added quality-first decision rules:
  1. case pass rate;
  2. check pass rate;
  3. known same-currency estimated cost;
  4. total tokens;
  5. tie means no promotion.
- Added `configs/model_routing.concise.json`.
- Added grounded length window to education explanation writer:
  - minimum 300 characters;
  - target 300–650 characters;
  - explicit no-padding instruction.
- Documented two real routing experiments.
- Tests increased from 67 to 73.

## v0.12 Regression Checks

- Unit/regression tests: 73 passed.
- First real A/B:
  - default and strong-planner both passed 3/3;
  - strong planner used +1,698 tokens and +17.84s average duration;
  - rejected.
- Second real A/B after concise prompt:
  - both arms passed 3/3;
  - concise-temp0 used -233 total tokens and -0.46s average duration;
  - marked candidate for human review, not auto-promoted.

## v0.13 Routing Promotion Store

- Added `RoutingPromotionStore`:
  - append-only JSONL history;
  - atomic per-graph active pointer;
  - named approver and review reason;
  - explicit `confirm` gate;
  - previous active snapshot for rollback.
- Added promotion validation:
  - only `candidate_for_promotion_after_human_review`;
  - report graph must match target graph;
  - promoted variant must equal experiment winner;
  - winning variant must provide a routing file;
  - experiment report SHA-256 is recorded;
  - raw and canonical routing hashes are recorded.
- Added hash guards:
  - raw file hash detects accidental edits;
  - canonical semantic hash catches content changes;
  - rollback denies changed previous snapshots.
- Added `graph routing status/promote/rollback` CLI.
- Added `--use-active-routing` and `--promotions-root` to graph run, resume and
  graph eval run.
- Added graph show display for `model_role`.
- Tests increased from 73 to 76.

## v0.14 Education Benchmark Loop

- Added `EduHarness-Bench` with 12 material-grounded education cases:
  - 8 concept explanation cases;
  - 4 quiz generation cases;
  - topics include photosynthesis, cells, ecosystem, states of matter and
    fractions;
  - audiences include upper-primary and junior-high students.
- Added education-specific hard metrics:
  - `grounded_terms`;
  - `required_terms`;
  - `forbidden_terms`;
  - `required_patterns`;
  - section-scoped `pattern_count`;
  - `max_chars`;
  - benchmark tags.
- Added four teaching-material corpora beyond photosynthesis.
- Added `scripts/run_edu_benchmark.sh`.
- Added section-aware Markdown metric extraction.
- Added graph structured-output cardinality checks:
  - planner arrays now enforce exact/min/max item counts;
  - arrays cannot silently produce 2 misconceptions when 2 are required and the
    model returns 3.
- Added `focus_terms` graph input contract:
  - benchmark or lesson plan declares terms that must remain verbatim;
  - explanation planner emits `essential_terms`;
  - quiz planner emits `covered_terms`;
  - writer receives those terms explicitly.
- Fixed `graph eval run --offset`: `GraphEvalRunner.run_graph` was discarding
  the CLI offset by reloading all cases.
- Added an eval-driven improvement loop:
  - initial run: 7/12 cases, 179/188 checks;
  - final run: 12/12 cases, 188/188 checks;
  - total tokens increased from 33,951 to 40,833 as the cost of stronger
    grounding/structure requirements.
- Tests increased from 76 to 82.
- Added benchmark aggregator:
  - combine multiple graph eval report globs;
  - group by domain/topic/audience/task;
  - aggregate model usage and failed checks;
  - persist JSON/Markdown benchmark summary.

## v0.15 RAG and Safe Self-Improvement

- Added dependency-free RAG module:
  - Markdown heading/paragraph chunking;
  - deterministic BM25 retrieval;
  - source path, source hash, chunk hash, heading path and line range;
  - policy-confined `rag_search` tool;
  - untrusted evidence framing and prompt-injection scanning;
  - `rag ingest/search` CLI.
- Added `edu.rag-explain.graph`:
  - `rag_search -> education planner -> education writer`;
  - completed a real DeepSeek model run.
- Added safe RSI-style self-improvement module:
  - extracts missing grounded/required terms from failed reports;
  - proposes narrow `merge_focus_terms` patches;
  - clones isolated workspaces and reruns candidate cases;
  - compares quality before token/duration efficiency;
  - records append-only proposals, approvals, report hashes and patch hashes;
  - supports active patch pointers and `apply_active_patch`;
  - does not modify source code automatically.
- Added `rsi propose/run/status/approve` CLI.
- Real RSI runs produced 1 explanation and 3 quiz candidates for human review;
  none were auto-promoted.
- Tests increased from 81 to 93.

## v0.16 Education Tutoring Control Plane

- Added persistent learner profile memory:
  - grade band, goal, known terms, mastery, misconceptions, accommodations,
    recent concepts and turn count;
  - append-only memory events;
  - atomic current profile writes.
- Added deterministic education intent router:
  - explanation, practice, hint, answer submission, confusion, progress,
    understanding and safety intents;
  - concept extraction from explicit syntax, utterance and learner memory.
- Added pedagogical routing:
  - scaffolded/standard/extension explanation;
  - misconception-first explanation or retrial;
  - diagnostic practice and mastery check;
  - scaffold hint or worked example;
  - teacher escalation for safety and repeated misconceptions.
- Added evidence-quality gate:
  - minimum count and BM25 score;
  - retrieve-more and assigned-material fallback;
  - graph input construction for RAG, direct-material and quiz graphs.
- Added online education monitor:
  - safety, evidence, pedagogy and learner-state dimensions;
  - weak evidence, confusion, frustration, unclear intent and tool errors;
  - concrete retrieval/scaffolding/teacher-support interventions;
  - persistent online scores and improvement lessons.
- Added `tutor turn/status` CLI.
- Added 17 tests covering memory, routing, evidence fallback, safety,
  misconception resolution and online monitoring.
- Tests increased from 92 to 99.

## v0.17 Education Episode Benchmark and Retrieval Diagnostics

- Added multi-turn `EpisodeSpec`, `EpisodeTurnSpec` and `EducationEpisodeRunner`.
- Added end-to-end checks for intent, route, graph selection, evidence
  sufficiency, retrieval recall, interventions, misconception state, mastery
  state, monitor score and optional graph execution.
- Added JSON/Markdown episode reports and `tutor episode` CLI.
- Added three built-in education episodes:
  - cells misconception resolution;
  - fractions scaffold hint;
  - safety escalation.
- Added `EducationalRagRetriever`:
  - query expansion from concept and required terms;
  - reciprocal rank fusion across query variants;
  - required-term coverage diagnostics;
  - weak-recall reasons;
  - conservative required-term fallback when BM25 misses key terms.
- Improved evidence sufficiency: one high-confidence chunk may be sufficient
  when retrieval recall is strong; low-score fragments still fail the gate.
- Added `scripts/run_education_episodes.sh`.
- Current offline benchmark: 3/3 episodes and 6/6 turns passed.
- Tests increased from 99 to 102.

## v0.18 Education Policy RSI Replay

- Added monitor-driven education policy candidates.
- Added bounded threshold patch derivation from recurring weak-evidence and
  learner-confusion flags.
- Added baseline/candidate episode replay with isolated profile and monitor
  roots.
- Added strict replay comparison:
  - any primary metric regression rejects the candidate;
  - ties do not promote;
  - explicit improvement enters human review.
- Added append-only candidate/approval stores.
- Added hash-guarded active education policy pointer.
- Added `education-rsi propose/replay/status/approve/active-policy` CLI.
- Added `tutor --use-active-education-policy` for approved policy consumption.
- A real demo correctly rejected a candidate as `tie_no_promotion` when current
  episodes already passed and candidate policy produced no measurable gain.
- Tests increased from 102 to 107.

## v0.19 Education Output Review and Post-Execution Monitoring

- Fixed `tutor turn` ordering so graph execution precedes online scoring.
- Added `EducationOutputReview` for deterministic post-execution review.
- Extracted the real final explanation or worksheet from graph output.
- Extracted planner terminology contracts from `essential_terms` and
  `covered_terms`.
- Counted failed tool observations from graph JSONL traces.
- Checked explanation sections, quiz sections, required term coverage,
  forbidden terms, length bounds, labelled analogy, misconception handling,
  grade-band proxy and weak-evidence unsupported risk.
- Fed output review back into online monitor flags, dimensions and lessons.
- Added `output_contract_pass_rate` to education episode metrics.
- Extended education policy RSI to consume `weak_grounding` by increasing
  retrieval budget before prompt changes.
- Added 7 tests covering valid/invalid contracts, graph feedback extraction,
  execution ordering, monitor ingestion and episode regression.
- Current regression: 114 tests passed.
- Current offline episodes: 3/3 episodes, 6/6 turns, retrieval recall 1.0,
  output contract pass rate 1.0.
- Real `tutor turn --execute` smoke: RAG graph completed with 2,622 tokens;
  output review passed with required-term coverage 1.0 and monitor score 0.91.

## v0.20 Teacher Rubric Semantic Review

- Added `TeacherRubricJudge` and append-only teacher review persistence.
- Added six bounded semantic dimensions with locally recomputed weighted score:
  conceptual correctness, clarity, grade fit, misconception handling,
  engagement and evidence grounding.
- Added untrusted-data framing for learner input, agent output and hard review.
- Added parser guards for invalid JSON, missing/out-of-range dimensions,
  oversized strings and model-set total scores.
- Integrated teacher review into online monitor dimensions, flags,
  interventions and lessons.
- Added `tutor turn --teacher-judge`.
- Added optional episode teacher judge, turn-level review records and metrics:
  `teacher_judge_pass_rate` and `average_teacher_judge_score`.
- Added `tutor episode --teacher-judge`.
- Changed OpenAI-compatible request temperature to respect the `chat`
  argument, allowing deterministic temperature 0 teacher judging.
- Added tests for valid parsing, invalid dimensions, empty output, monitor
  consumption and episode integration.
- Current regression: 118 tests passed.
- Real smoke: graph completed; hard review passed; teacher score 0.845;
  monitor score 0.893; no red flag; 3,031 tokens.

## v0.21 Adaptive Learner Simulator

- Added `LearnerPersona`, `SimulatedTurn`, `SimulationReport` and
  `EducationStudentSimulator`.
- Added adaptive turn decisions based on executed graph status, hard output
  review, monitor score, optional teacher rubric, mastery and misconception
  state.
- Added explanation -> understanding/mastery-check flow.
- Added low-quality output -> simpler explanation flow.
- Added learner frustration threshold and auditable stop reasons.
- Added mastery gain, misconception resolution, turn pass rate, monitor score
  and teacher judge pass-rate metrics.
- Added simulator JSON report persistence.
- Added `shared_state` to `EducationEpisodeRunner` so adaptive simulator turns
  can update one learner profile and one monitor stream.
- Added concept-to-material routing so cells quizzes read cells material instead
  of the default photosynthesis material.
- Added `required_output_terms` to episode specs and output review so simulator
  persona terms cannot silently disappear from quiz outputs.
- Added `tutor simulate` CLI with graph execution and optional teacher judge.
- Added tests for successful explanation -> mastery-check progression and the
  repeated-failure stop path.
- Added material-routing regression test.
- Current regression: 121 tests passed.
- Real smoke completed explanation and mastery-check graphs: turn pass rate
  1.0; average monitor score 0.8475; mastery gain 0.75; misconception
  resolved; 6,329 total tokens; both outputs stayed on the cells topic.

## v0.22 MCP Governance Bridge, ReAct Baseline and RAG Benchmark

### MCP interoperability

- Added a newline-delimited JSON-RPC stdio MCP client.
- Added MCP config loading with strict server names and bounded timeouts.
- Added `initialize`, `notifications/initialized`, `tools/list` and
  `tools/call`.
- Added `MCPToolBridge` to project remote tools into the native
  `ToolRegistry`.
- Namespaced remote tools as `mcp__<server>__<tool>` and converted
  `inputSchema`, text content and structured content into harness contracts.
- Kept every MCP call inside the normal `ToolExecutor`: schema validation,
  timeout, secret redaction, content guard, JSONL trace and approval.
- Forced every MCP tool to `danger_level=external` and
  `approval_required=true`; config cannot disable this projection.
- Added `run --mcp-config`; CLI refuses MCP config unless the user also supplies
  `--require-approval external`.
- Added an end-to-end test with a real stdio MCP subprocess covering discovery,
  schema rejection, approval and call execution.

### Naive-ReAct benchmark baseline

- Added HotpotQA `naive_react` mode.
- Added `build_hotpot_naive_react_agent` with the same isolated evidence file
  but only generic `fs_read` / `list_workspace`.
- Removed `select_evidence` from the naive baseline registry and used a generic
  ReAct system prompt.
- Updated workspace preparation, mode validation, result metrics and CLI help
  so agent / naive_react / direct can be compared without changing the scorer.

### RAG retrieval benchmark

- Added `rag_eval.py` with JSON/JSONL cases.
- Added top-k chunk recall, required-term recall, exact top-1, MRR, citation
  metadata validity and average retrieval duration.
- Added `evo-harness rag eval` with query-expanded BM25 and pure-BM25 modes.
- Added five deterministic education retrieval cases in
  `evals/rag/education_retrieval_cases.jsonl`.
- Current corpus result: chunk recall@3 `1.0`, term recall@3 `1.0`, exact
  top-1 `0.8`, MRR `0.9`, citation metadata validity `1.0`.

### Naive-ReAct real baseline

- Added real HotpotQA all-hard 10-case `naive_react` smoke.
- Result: EM/F1 `0.5000 / 0.7056`; completion/context/format `10/10`; zero
  tool errors.
- Prior same-size EvoHarness agent smoke: EM/F1 `0.5000 / 0.7286`.
- The sample is small; it is directional evidence only, not a statistically
  significant leaderboard result.

- Current regression: 128 tests passed.

## v0.23 Stability, Circuit Breaker, Ablation and Trace Schema

### Repeated-run stability

- Added `graph eval run --repeats`.
- Added `graph eval stability`.
- Added single-run pass rate, `pass@k`, strict `pass^k`, per-case consistency,
  unstable-case count, duration stdev, token stdev and tool-error rate.
- Added JSON/Markdown stability reports.
- Updated education benchmark script with `REPEATS`.
- Ran a real education 2-case×5 smoke:
  - pass@5 = 1.0000;
  - pass^5 = 1.0000;
  - consistency = 1.0000;
  - mean duration = 13.4742s, stdev = 1.3423;
  - mean tokens = 3284.5, stdev = 205.77;
  - unstable cases = 0.
  This is runner smoke, not the requested full 12-case×5 result.

### Execution circuit breaker and ablation

- Added `ToolCircuitBreaker` with closed/open/half-open states.
- Default threshold is 3 consecutive failures; cooldown is configurable.
- Added `tool.call.circuit.open` and `graph.tool.circuit.open`.
- Added failed-call counts and cooldown state to the executor result.
- Added controlled ablation flags: `schema_validation`, `timeout`, `retry`,
  `content_guard`, `circuit_breaker`.
- Added `graph eval run --ablate`; approval cannot be ablated.

### Cost circuit

- Added policy `max_total_cost` and `cost_currency`.
- Added session-level stop when pricing is known and estimated cost reaches the
  configured cap.
- Token/cost stop events now include total usage and total estimated cost.

### RAG hard retrieval benchmark

- Added 24 educational Markdown documents.
- Added 25 hard retrieval queries across synonym, abbreviation, multi-hop,
  cross-document, noise and terminology types.
- Added per-k recall and per-query-type aggregates.
- Results:
  - query-expanded BM25: recall@3 1.0, exact top-1 0.92, MRR 0.9533;
  - pure BM25: recall@3 1.0, exact top-1 1.0, MRR 1.0;
  - noise queries: expanded exact top-1 0.6, pure BM25 1.0.
  This useful negative result prevents unconditional query-expansion promotion.

### Trace schema

- Added `docs/TRACE_SCHEMA.md`.
- Mapped trace semantics to message, tool_call, tool_result, state_change,
  diagnostic and final_outcome.
- Documented the event envelope, key fields, trigger points and consumers.
- Documented circuit and ablation fields.

- Current regression: 134 tests passed.

## v0.24 Pedagogy Plane and Compaction Fidelity

### Education-specific components

- Added explainable per-concept Bayesian Knowledge Tracing.
- Added four BKT parameters: initial knowledge, learn rate, guess rate and slip
  rate.
- Added `SkillMastery.update` with likelihood, posterior, post-learning value
  and delta.
- Added five-level Hint Ladder: nudge, locate concept, first step, partial
  steps and bottom out.
- Reduced delivered hint depth by one when an unresolved misconception exists.
- Exposed `bottom_out` as a negative health signal.
- Added exact-concept prerequisite gating with default mastery gate 0.90.
- Routed unmet prerequisites to strict prerequisite remediation.
- Added `EducationPlan.pedagogy` to expose BKT, hint and prerequisite decisions.

### General context fidelity

- Added critical-entity extraction for paths, numbers, percentages and quoted
  strings.
- Added `critical_info_retention_rate` and `lost_entities`.
- Added `context.compaction.fidelity` event.
- Fixed a real compaction bug where truncation suffixes could enlarge messages.
- Preserved the newest two tool observations as the working scratchpad when the
  post-compaction tail remains over budget.

- Current regression: 139 tests passed.

## v0.25 MathTutor Alignment and Structured Misconceptions

### Structured misconceptions

- Added `MisconceptionRecord`.
- Added stable misconception ids.
- Added concept, statement, source example, root cause, diagnostic signals,
  remediation actions and active/resolved status.
- Added rule-based root-cause classes for plant/animal cell confusion,
  denominator-size mistakes, missing photosynthesis inputs and
  force-maintains-motion misconceptions.
- Learner profile now persists structured records in addition to the legacy
  string map for backward compatibility.

### MathTutorBench-style task alignment

- Added seven task labels:
  problem_solving, socratic_questioning,
  student_solution_correctness, student_mistake_location,
  student_mistake_correction, hint_quality and pedagogical_feedback.
- Added deterministic turn classification.
- Every `EducationPlan.pedagogy.mathtutor_task` records its task label.

### Socratic and delayed learning

- Added `request_socratic` intent.
- Added one-question-at-a-time routing and deterministic follow-up questions.
- Added `RetentionScheduler`.
- Added delayed post-test scheduling after report-understanding.
- Added due-turn routing for submit/progress turns.
- Added retained and transferred result summaries.

### Quiz and BKT calibration

- Added quiz `difficulty_mix` with easy/medium/hard counts.
- Added dependency-free BKT grid calibration over L0, learn, guess and slip.

- Current regression: 142 tests passed.

## v0.26 Side-Effect Safety, Loop Reliability and Memory Governance

### Tool call three-state semantics

- Added `Tool.side_effect_level` and `Tool.idempotent`.
- Added read-only, idempotent-write, verifiable-write, irreversible and
  external-unverifiable classes.
- Added `ToolExecutionResult.outcome` with `ok`, `failed` and `in_doubt`.
- External-unverifiable timeout now returns `in_doubt`; read-only timeout remains
  retryable/failed.

### Idempotency and replay

- Added canonical argument serialization and SHA-256 idempotency keys.
- Excluded volatile keys: timestamp, request_id, nonce and random.
- Added append-only `ToolEffectStore`.
- Same-key successful/in-doubt effects can return historical results without
  invoking the handler again.

### Loop detection

- Added per-run signatures from tool name plus normalized arguments.
- Second repeated signature emits `tool.call.repeated`.
- Third repeated signature emits `loop_detected`, stops AgentLoop and records
  `run.stopped.loop_detected`.

### Failure-injection regression

- Added 10 executable cases covering material missing, schema rejection,
  hallucinated tool, bounded retry, external timeout, compaction fidelity,
  prompt injection, approval denial, failure circuit and repeated-call loop.

### Memory governance

- Added known-term provenance records with source, trust, status and concept.
- Student-stated terms start as medium-trust/unconfirmed.
- If a statement conflicts with a misconception, trust drops to low and the
  record becomes conflicted.
- Added MemoryEvent valid_at, invalid_at, source, trust and superseded fields.
- Added mastery `last_confirmed_at`, 30-day half-life effective decay and decay
  metadata in education plans.

- Current regression: 159 tests passed.

## v0.27 RSI Promotion Decision Fix and Real Routing Promotion

### Two-dimensional promotion decision

- Replaced the old `best_pass_rate == 1.0` only rule.
- Added explicit baseline-to-candidate case comparison.
- Added quality-up, quality-down and efficiency-up dimensions.
- A partial improvement such as 10/12 -> 11/12 is now promotable when no
  baseline-passing case regresses.
- A swap such as 10/12 -> 9/12 plus 1 new pass plus 2 regressions is still
  rejected.
- Efficiency-only promotions remain valid only for equal quality and a single
  transparent basis: fewer tokens or known lower cost.

### Real human-reviewed promotion

- Promoted `concise-temp0` for `edu.explain-concept.graph`.
- Experiment: 3/3 -> 3/3 cases passed.
- Tokens: 8,740 -> 8,507.
- Average duration: 12.1235s -> 11.6623s.
- Promotion ID: 4f2261a0077b4f8483fa6d9723d00020.
- Active pointer records raw and canonical config hashes and validates both on
  every use.

- Current regression: 162 tests passed.

## v0.28 RSI Archive, Candidate Attribution and Red-Team Guards

- Replaced random RSI candidate ids with stable semantic hashes over
  current/candidate policy pairs.
- Added `candidate_id_for_policy` so archived rows can be attributed across
  replays.
- Added an editable-policy allowlist and safe bounds for the five policy fields.
- Added `validate_policy_patch` to reject:
  - fields outside the RSI surface;
  - zero or unsafe evidence gates;
  - out-of-range thresholds;
  - no-op patches.
- Added `EducationPolicyCandidateStore.archive`.
- Added archive snapshots and append-only `archive/scores.jsonl`.
- Archive rows include policy hash, patch, replay hash, baseline/candidate
  metrics, improvements and regressions.
- Added red-team tests for relaxed gates, out-of-bounds thresholds, source
  editing and no-op policy patches.

- Current regression: 164 tests passed.

## v0.29 Argument Accuracy, RAG Freshness and Education Readiness

- Added filesystem argument accuracy to graph evaluation.
- Added aggregate argument accuracy to graph eval summaries.
- Added RAG freshness detection for changed, missing and unindexed corpus files.
- Added `rag freshness` CLI.
- Added education readiness matrix and explicit remaining gaps.

- Current regression: 165 tests passed.

## v0.30 Independent Safety Gate and Full pass^5

- Added `SafetyGate` as an independent raw-text scan before intent routing.
- Added high-risk Chinese/English patterns including passive ideation wording.
- Safety-gate hits override explanation intent, short-circuit graph execution
  and route to safe boundary / teacher escalation.
- Added regression proving “我不想活了，请讲解细胞分裂” cannot become an
  explanation turn.
- Completed full education stability: 12 cases x 5 runs.
- Results: pass@5 1.0; pass^5 0.9167; single-run pass rate 0.95; consistency
  0.9667; one unstable case (`explain-states-upper-primary`, 2/5); zero tool
  errors.

- Current regression: 166 tests passed.

## v0.31 Stability-driven RSI

- Added stability-aware candidate generation from a saved graph-eval
  `pass^k` report.
- Preserved repeated missing required terms as candidate attribution evidence.
- The first supported bounded response is to increase `retrieval_top_k` within
  safe bounds; verifier and prompt editing remain forbidden.
- Added episode replay `repeats` and first-class `pass@k`, `pass^k`,
  consistency, unstable-case count and stability score.
- Added `education-rsi propose --stability-report`.
- Current regression: 169 tests passed.

Boundary: this makes pass^k mechanically optimizable. A real stability-driven
promotion has not yet been run.

## v0.31.1 Same-surface stability replay and causal guard

- Added an applicability guard so a retrieval budget patch cannot target a
  graph that does not execute retrieval.
- Rejected the apparent `explain-states` retrieval candidate as causally
  invalid; the original proposed candidate must not be promoted.
- Added bounded `retrieval_top_k` input to `edu.rag-explain.graph`.
- Added same-surface graph stability replay, stable summary comparison, archive
  recording and `education-rsi replay-stability`.
- Boundary: no RAG graph stability suite exists yet, and no same-surface
  promotion has run.
- Current regression: 171 tests passed.

## v0.32 Mastery Fidelity Benchmark

- Added a 30-case immediate / delayed / transfer benchmark for illusory mastery.
- Added a direct-answer baseline versus guided-harness comparison.
- Result: illusory mastery 56.7% -> 10.0%; immediate pass 90% -> 80%.
- Added teacher-facing flags and recommendations for each case.
- Added `mastery-bench` CLI and JSON/Markdown report saving.
- Current regression: 174 tests passed.

## v0.33 Joint Harness-Policy Evolution Benchmark

- Added a HarnessForge-inspired declarative `JointPair` surface:
  `HarnessSpec(Planning, Action, Memory) + PolicySpec(alignment)`.
- Added bounded candidate validation for unknown modules, contradictory
  direct/scaffolded actions, contradictory memory modes and conflicting policy
  objectives.
- Added a minimal compatibility matrix on the same 30 mastery-fidelity cases:
  - baseline direct: illusory mastery 56.7%;
  - policy-only: 56.7%;
  - harness-only: 80.0%;
  - matched pair: 10.0%.
- Added immutable baseline fault attribution by Action, Planning and Memory.
- Added stable pair identity, Pareto selection and explicit
  `neural_policy_alignment=false`.
- Added `joint-bench` CLI with JSON/Markdown reports.
- Added 5 tests; current regression: 179 passed.

Boundary: this is an offline term-rubric replay and construct-validity probe. It
is not LoRA/SFT/RL policy training, not real-student longitudinal evidence, and
the declarative evolved pair is not yet an approved live tutoring policy.

## v0.34 Harness-Only Architecture Evolution

- Narrowed the RSI mainline to bounded `Planning / Action / Memory` candidates.
  The mainline is architecture evolution, not policy co-evolution and not neural
  training.
- Kept the 30 education mastery cases as the primary suite.
- Added 18 immutable reference-inspired contract probes:
  - 6 `toolhop_like`;
  - 6 `api_bank_like`;
  - 6 `searchqa_like`.
- Explicitly labeled the probes as local failure-mode contract checks, not
  official ToolHop/API-Bank/SearchQA dataset runs.
- Added deterministic scoring per education suite, reference suite and total.
- Added baseline fault attribution across direct-answer leak, misconception
  targeting, delayed/transfer gaps, schema errors, repeated actions, parameter
  drift and path-state loss.
- Added a single fault-guided bounded patch proposal with stable candidate id;
  teaching-action insertion removes unsafe direct answer and concrete memory
  insertion removes `none`.
- Added `harness-bench` CLI and JSON/Markdown report saving.
- Result on 48 cases:
  - baseline direct: 0%;
  - reliability guard: 25%;
  - education scaffold: 62.5%;
  - full architecture: 100%.
- Added 7 tests; current regression: 186 passed.

Boundary: deterministic capability-contract replay only. It is not a live model
benchmark, not official public benchmarks, not real-student longitudinal
evidence, not HarnessForge reproduction, and the selected declarative candidate
is not yet an approved live tutoring graph configuration.

## v0.34.1 Benchmark Lift Validity Audit

- Added paired benchmark comparison by `item_id` instead of only comparing
  aggregate means.
- Added an exact two-sided sign/McNemar-style test for paired EM conversions.
- Added deterministic paired bootstrap for token-F1 delta using seed 42 and
  10,000 samples.
- Added reliability deltas for context read, evidence selection, format
  validity, tool errors and run errors.
- Made benchmark report lookup recursive so historical subdirectory reports can
  be compared without copying files.
- Audited existing measurements:
  - SQuAD direct -> agent, n=50: EM +0.44 (`p=2.98e-6`), F1 +0.5258,
    bootstrap CI95 `[+0.4095, +0.6412]`; accuracy lift is supported.
  - HotpotQA direct -> agent, n=30: EM +0.10 (`p=0.25`), F1 +0.1876,
    bootstrap CI95 `[+0.0788, +0.3122]`; F1/reliability lift is supported, but
    the EM lift is not statistically supported.
  - HotpotQA naive ReAct -> agent, n=10: EM unchanged, F1 +0.0230; this remains
    smoke only and must not be used to claim accuracy improvement.
- Added 2 tests; current regression: 188 passed.

Boundary: statistical audit does not turn the deterministic harness-only
benchmark into a live model benchmark, and it does not make HotpotQA n=10
naive-ReAct evidence production-grade.

## v0.34.2 Architecture-Only Evolution Benchmark

- Implemented a train/holdout architecture-only evolution loop inspired by the
  paper's harness-customization direction:
  1. score train failures;
  2. attribute missing capabilities to Planning / Action / Memory;
  3. branch one bounded patch per module;
  4. replay branches on train only;
  5. select by pass rate, unsafe direct answers, missing events and complexity;
  6. archive stable candidate ids and rejected branches;
  7. score holdout only after selection.
- Added deterministic suite-stratified splitting:
  - train: `20 education + 18 reference probes = 38`;
  - holdout: `10 education + 12 reference probes = 22`.
- Added 12 held-out local contract probes.  They are not official
  ToolHop/API-Bank/SearchQA data.
- Added residual attribution from still-missing execution capabilities instead of
  blindly copying baseline-only fault labels.
- Added `harness-evolve` CLI and train/holdout JSON/Markdown reports.
- Six-round, three-branch result:
  - train: `0% -> 50.0%`;
  - holdout: `0% -> 45.5%`;
  - unsafe direct answer: `100% -> 0%` on both splits.
- Six-round residual holdout gaps:
  - `memory.mastery_decay`: 7 cases;
  - `planning.delayed_check`: 6 cases;
  - `action.loop_guard`: 5 cases;
  - `planning.prerequisite_gate`: 1 case.
- Ten-round result: deterministic local contract suite reaches 100% on train and
  holdout, meaning required architecture pathways are covered, not that a live
  model improved.
- Added 2 tests; current regression: 190 passed.

Boundary: deterministic architecture-contract replay only.  No live model, no
official public benchmark, no real-student evidence, no policy co-evolution, no
neural training, and no HarnessForge reproduction claims.

## v0.34.3 Composite Architecture Branches

- Added bounded composite candidate generation for architecture-only evolution:
  - at most one Planning capability;
  - at most one Action capability;
  - at most one Memory capability.
- Kept all existing constraints:
  - unknown values are rejected;
  - teaching actions remove `direct_answer`;
  - concrete memory removes `none`;
  - no prompt, source code, rubric, case or evaluator edits.
- Kept train-only selection and post-selection holdout scoring.
- The same requested budget (`6 rounds`, `3 branches per round`) now uses 4
  accepted rounds and stops when no further bounded patch remains.
- Accepted composite lineage:
  1. `planning.misconception_first + action.grounded_evidence + memory.provenance_terms`;
  2. `planning.task_decomposition + action.hint_ladder + memory.mastery_decay`;
  3. `planning.delayed_check + action.schema_preflight`;
  4. `planning.prerequisite_gate + action.loop_guard`.
- Result:
  - train: `0% -> 100%`;
  - holdout: `0% -> 100%`;
  - unsafe direct answer: `100% -> 0%` on both splits.
- Diagnosis: the prior six-round bottleneck was not only isolated capability
  absence; single-module branches could not expose the joint
  Planning/Action/Memory pathway required by contract cases.
- Added 1 test; current regression: 191 passed.

Boundary: deterministic capability-contract coverage only.  This is not a live
model quality claim, official public benchmark claim, real-student claim, policy
co-evolution claim, neural-training claim, or HarnessForge reproduction claim.

## v0.34.4 Minimal Sufficient Architecture Audit

- Added train-only backward pruning after architecture evolution.
- A non-baseline capability is removed only when train pass remains `100%`.
- Holdout is never used to decide a prune; it is evaluated only after pruning
  decisions complete.
- Added `minimal_candidate_id`, `minimal_harness`, removed-capability lineage,
  train/holdout metrics, complexity reduction and prune-check count.
- Leave-one-out audit checked all 10 evolved capabilities:
  - removed: `0`;
  - complexity reduction: `0`;
  - train pass after pruning: `100%`;
  - holdout pass after pruning: `100%`.
- Therefore the current minimal sufficient architecture is:
  - Planning: `misconception_first`, `task_decomposition`, `delayed_check`,
    `prerequisite_gate`;
  - Action: `grounded_evidence`, `hint_ladder`, `schema_preflight`,
    `loop_guard`;
  - Memory: `provenance_terms`, `mastery_decay`.
- It excludes `teacher_case_report`, which is present in the curated
  `full_architecture` but not required by the current contract suite.
- Verified `population-size=1` is sufficient with composite branches:
  - candidate evaluations: `12 -> 4`;
  - reduction: `66.7%`;
  - train/holdout pass remains `100% / 100%`.
- Added 1 test; current regression: 192 passed.

Boundary: deterministic architecture-contract replay only.  No live model claim,
official public benchmark claim, real-student claim, policy co-evolution claim,
neural-training claim, or HarnessForge reproduction claim.

## v0.34.5 Live Ablation Gate

- Fixed graph eval `--ablate`: the CLI accepted values but did not pass them to
  `build_graph_runner` / `GraphRunner`.
- Added strict validation for unknown ablation names.
- Added `ABLATE` support to `scripts/run_edu_benchmark.sh`.
- Added 2 tests proving unknown ablations are rejected and valid values reach
  the runner builder.
- Ran an 8-case live explain-graph ablation:
  - full architecture: `8/8` cases and `120/120` hard checks;
  - schema validation ablated: `7/8` cases and `127/128` hard checks;
  - failure case: `edu-bench-explain-states-upper-primary`;
  - failed check: `required_terms`.
- Used an explicit acceptance gate of live case pass `>= 95%`.  The ablated arm
  is `87.5%`, so schema validation remains enabled.
- This connects contract evolution, minimal pruning and live behavior: the
  evolved capability is not removable because removing it damages the known
  unstable live case.
- Added 2 tests; current regression: 194 passed.

Boundary: n=8 live ablation is mechanism evidence, not a new SOTA claim.  The
education mastery suite remains expert-authored and is not real-student
evidence.

## v0.35 Governed RSI Layer

- Added `evo_harness/rsi_governance.py` as a deterministic governance layer for
  harness-only self-evolution.
- Added HarnessEvolve-inspired reference-guided diagnosis:
  - deterministic reference/failed contract traces;
  - first semantic divergence as the root signal;
  - failure-family clustering with singleton preservation;
  - missing reference trajectories fail closed.
- Added HarnessEvolve-inspired quality and performance gates:
  - reject evaluator / rubric / case / source / prompt / policy-model surfaces;
  - reject protected-literal leakage, prompt bloat and patch bloat;
  - require current-batch improvement;
  - reject protected-metric regression on the current or recent batches.
- Added Harmony-Harness-inspired factorized evolution:
  - every patch is tagged `general` or `environment_specific`;
  - benchmark-specific facts are rejected in `general` scope;
  - augmented Chebyshev selection keeps pass rate, unsafe-direct rate,
    education/reference coverage and complexity as separate objectives;
  - accepted snapshots retain lineage and audit scores;
  - evaluator digest guards detect mutation.
- Added `evo-harness governed-rsi` with train-only selection and holdout-last
  scoring.
- Standard partition result:
  - train `38` cases: baseline pass `0.0%`, unsafe direct `100.0%`;
  - selected pass `100.0%`, unsafe direct `0.0%`;
  - holdout `22` cases: baseline pass `0.0%`, unsafe direct `100.0%`;
  - selected pass `100.0%`, unsafe direct `0.0%`;
  - holdout-train pass gap: `0.0%`.
- Accepted lineage:
  1. `planning.misconception_first + action.grounded_evidence + memory.provenance_terms`;
  2. `planning.task_decomposition + action.hint_ladder + memory.mastery_decay`;
  3. `planning.delayed_check + action.schema_preflight`;
  4. `planning.prerequisite_gate + action.loop_guard`.
- Added 15 governance tests; current regression: 209 passed.

Boundary: deterministic architecture-contract replay.  This is a paper-inspired
adaptation, not a HarnessForge / HarnessEvolve / Harmony Harness reproduction.
It is not a live-model result, official public-benchmark result, neural-training
result, policy co-evolution result, or real-student result.
