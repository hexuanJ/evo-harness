# Production Harness Research Notes

## Scope

This note records the public research used to move EvoHarness away from a
“demo plus a few evals” project. It combines three evidence types:

1. Chinese community discussions from Zhihu and public search snippets related
   to RedNote/Xiaohongshu interview topics.
2. Local snapshots of production-oriented open-source harnesses.
3. Our own benchmark and failure traces.

We did not log into or scrape private RedNote comment APIs. Therefore we do not
claim to have read every Xiaohongshu comment. The public search results and
job/interview summaries below were used only as signals.

## Community signals

Repeated themes in public Agent Harness discussions and interview notes:

| Theme | Why interviewers/business owners care | EvoHarness answer |
|---|---|---|
| Context management | Tool outputs quickly overflow the prompt and make later steps worse | Deterministic `ContextManager`, event `context.compacted` |
| Tool argument validation | Model-generated JSON must not enter file/network handlers directly | `schema.py` + mandatory `ToolExecutor` gate |
| Timeout/retry/degradation | Real tools fail transiently; retry should be bounded and observable | Per-tool timeout, retry policy, `tool.call.retry/timeout` |
| Cost observability | A demo without token/cost accounting cannot be productionized | `model.usage`, cumulative `AgentRunResult.total_usage`, token budget |
| Trace/replay/bad-case debugging | Need to explain why one case failed and reproduce it | JSONL events, graph checkpoints, doctor/resume, eval reports |
| Security and approval | File writes and HTTP must have explicit boundaries | Workspace confinement, HTTP allowlist, node policies, danger levels |
| Business grounding | Agents are judged on domain constraints and regression, not novelty | Education skills/graphs/evals and public QA benchmarks |

Relevant public sources inspected through search included Zhihu questions on
“Agent Harness 工程实践” and “Harness Engineering 优秀样例”, plus public
Xiaohongshu job/interview snippets emphasizing Agent evaluation, trajectory
analysis, tool calls, memory, safety and deployment. These sources converge on
the same point: the harness is the deterministic control plane around a
probabilistic model.

## Open-source references in `vendor/`

| Project | Pattern borrowed | Current adoption in EvoHarness |
|---|---|---|
| `pi-mono/packages/agent` | Tiny event-driven loop; explicit turn lifecycle; provider abstraction; context transform hook | JSONL AgentLoop; ContextManager is our first `prepareRequest`-style transform |
| `deepseek-harness` | Tool execution pipeline with pre-execute, around-execute, post-execute, approval and final result observation | `ToolExecutor` is the first around-execution boundary: schema, timeout, retry, duration, redaction |
| `bytedance/deer-flow` | Explicit deep-research/graph orchestration and long-running state | GraphRunner, scoped tools, checkpoints, resume, verifier routing |
| `BerriAI/self-improving-agent` | Proposal + explicit human approval + regression before promotion | Roadmap for skill/graph patch promotion; not enabled automatically |
| `jennyzzt/dgm` / DGM | Archive and empirical fitness for candidate self-modification | Used only as future research direction; no unsafe self-code-editing |
| OpenAI Agents SDK / LangGraph fault-tolerance material | Tool retries and timeout are control-plane primitives, not optional helpers | Implemented and tested with synthetic transient failures |

## Why this is not “toy”

A toy project usually demonstrates a successful path. A harness needs to define
what happens on bad paths. v0.9 focuses on bad paths:

* malformed tool arguments are rejected before side effects;
* slow tools cannot block the loop forever;
* transient tool failures can be retried a bounded number of times;
* secrets in arguments/errors are redacted in trace;
* every token-producing request can be observed;
* a run can be stopped before exceeding a token budget;
* old tool observations can be truncated without breaking
  `assistant.tool_calls` / `tool` message pairing.

The next production gaps are human approval for `fs_write`/`http_get`, an
untrusted-content guard, model routing by node, and a promotion gate for
candidate skill/graph patches.

## 2026-11-02 update

The first two gaps above are now implemented in v0.10:

1. Approval is a pluggable execution boundary, not just a TODO.
2. Untrusted content has explicit framing and provenance.

The remaining strongest internship differentiators are model routing, versioned
cost config, signed approval persistence and a candidate patch promotion gate.

## 2026-11-02 routing update

Model routing and versioned cost config are implemented in v0.11. The next
strongest gaps are signed approval persistence, shadow routing/A-B promotion and
candidate patch promotion.

## 2026-11-02 routing A/B update

v0.12 adds paired routing experiments and uses them to reject one intuitively
appealing but inefficient route, while marking a concise grounded-prompt route
as a human-review candidate. This closes the gap between “routing is supported”
and “routing changes can be defended with reproducible evidence”.

## 2026-11-02 promotion update

v0.13 adds the final routing control loop: approved candidates become an
auditable active pointer, and rollback metadata preserves the previous config.
This turns the harness from an evaluation project into a small change-management
system for model routing.
