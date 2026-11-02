# Interview Pitch and FAQ

## 30-second version

EvoHarness is not “a LangChain demo”. It is a Python agent harness for
education workflows. Around an OpenAI-compatible model it has a deterministic
control plane: policy-gated tools, JSON Schema validation, approval, timeout and
retry, token/cost accounting, context compaction, JSONL traces, graph
checkpoints/resume, deterministic business verifiers, and public QA benchmarks.
The current version passes 60 unit/regression tests and two real education graph
evals while SQuAD/HotpotQA smoke runs remain stable.

## Two-minute technical version

The core principle is: **the LLM proposes; the harness disposes.**

The AgentLoop sends a system policy prompt and task to the model. When the model
returns a tool call, the tool arguments do not enter the handler directly.
They pass through:

```text
JSON Schema -> ApprovalPolicy -> Timeout -> Bounded Retry -> Redaction
```

Every side effect is policy-scoped. Reads are confined to the workspace, writes
default to `workspace/output`, HTTP uses an allowlist, and dangerous/network
tools can require an approval decision.

The trace is event-sourced. A run can be replayed from JSONL; a graph can be
resumed from a failed node. Education graph evals verify the executed node path,
grounding material, structured planner output, required sections, list
cardinality, safe write paths and output-file existence.

For long tool-heavy runs, a deterministic ContextManager truncates old tool
observations while preserving `assistant.tool_calls` / `tool` message pairing.
For safety, file/web/evidence content is marked as untrusted data. In graphs,
raw state remains available for deterministic verifiers, while model-facing
templates receive a provenance envelope. This avoids the common mistake of
corrupting business state just to make the prompt safer.

For cost and reliability, every provider response records token usage. Runs can
stop at a hard token budget, and graph results aggregate usage across nodes.
Price lookup is configurable; when a price is not configured, reports explicitly
say `pricing_known=false` instead of inventing a stale number.

Graph LLM nodes declare logical roles such as `planner` and `writer`. A
versioned routing file resolves each role to a concrete model and temperature.
Unknown roles fail before execution. Eval reports then show per-node model,
usage and estimated cost, so a routing decision can be defended with data
rather than intuition.

Routing changes are also evaluated with paired A/B experiments. For example, a
“stronger planner” arm passed all education checks but used more tokens and was
much slower, so it was rejected. A concise grounded-prompt arm preserved 3/3
pass rate while reducing total tokens and average duration, but was marked only
as a candidate for human review.

## Benchmark story

Earlier 30-sample baselines showed:

```text
HotpotQA direct  -> agent: EM 0.5333 -> 0.6333; F1 0.5989 -> 0.7865
SQuAD 50 direct -> agent: EM 0.2200 -> 0.6600; F1 0.3246 -> 0.8504
```

After later graph and production-control changes, same-direction 10-case
regressions remained:

```text
SQuAD:   EM/F1 = 1.0000 / 1.0000
HotpotQA: EM/F1 = 0.5000 / 0.7286
```

I deliberately do not call the latest 10-case HotpotQA subset a new SOTA result.
It is an all-hard regression subset used to prove that safety/context changes did
not break quality. The larger samples are for architecture-level baselines.

## Interview FAQ

### “这不是 toy 吗？”

 toy 的标准不是项目大小，而是坏路径是否被定义。EvoHarness 明确处理：
invalid arguments, denied approvals, tool timeout, transient failure, context
overflow, token budget exhaustion, graph failure/resume, unsafe writes and
prompt injection markers.

### “工具失败怎么办？”

`ToolExecutor` validates arguments first. Then it applies a per-tool timeout and
bounded exception retry. Duration and attempt count are recorded. Timeouts and
retries have separate trace events. A final failure becomes a normalized
observation, so the model can explain the limitation instead of crashing silently.

### “怎么防 prompt injection？”

The first layer is not a magic classifier. Tool content from files, HTTP and
evidence selection is framed as `[UNTRUSTED DATA]`, escaped, hashed and
lexically scanned. In graphs, raw state remains for deterministic checks and only
model-facing templates receive the envelope. It is defense-in-depth; semantic
injection filtering and policy enforcement remain separate concerns.

### “为什么不用 LangChain / CrewAI？”

I wanted a thin auditable runtime where every model request, approval decision,
tool execution, checkpoint and eval result has an explicit contract. Frameworks
are useful, but for an internship project I can explain and test a small control
plane better than a black-box orchestration stack. The design still borrows ideas
from Pi, DeepSeek Harness, DeerFlow and self-improving-agent.

### “怎么证明有价值？”

Three layers:

1. **Public benchmarks** prove tool-grounded QA helps versus no-context direct.
2. **Education graph evals** prove business constraints, sections, grounding and
   safe output paths.
3. **Failure traces** prove diagnosability. For example, a quiz run failed at
   348/350 characters, so the writer prompt gained an explicit grounded minimum
   length; the next eval passed.

### “自进化怎么做？”

Not automatic code self-modification. The safe path is:

```text
failure/feedback -> candidate skill or graph patch
                 -> eval regression
                 -> human approval
                 -> version bump
                 -> promotion
```

This follows the practical part of BerriAI-style self-improvement while keeping
the harness in control.

### “如果 planner 要强模型、writer 要便宜模型怎么办？”

That is already the default education graph design. The node only knows its
role (`planner` or `writer`), while `configs/model_routing.example.json` maps
the role to a model and temperature. Routing errors fail before graph side
effects, and reports expose `node_models`, `node_usage` and `node_cost`.

We do not promote a routing change on intuition. The routing A/B runner uses
isolated workspaces, pairs the same case IDs, compares quality before cost or
tokens, and refuses auto-promotion on ties or quality regressions.

After A/B, promotion is separate. A routing report only becomes active through
`graph routing promote` with a named approver, review reason, explicit confirm
flag, experiment hash, raw config hash and canonical semantic hash. The active
pointer stores the previous snapshot, so rollback is auditable rather than a
manual file edit.
