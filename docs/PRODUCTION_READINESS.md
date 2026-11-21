# Production Readiness

## Current control surfaces

| Area | v0.8 behavior | v0.9 behavior |
|---|---|---|
| Tool schema | Exposed to model, manually trusted | Enforced before handler execution; MCP tools projected into same contract |
| Tool execution | Direct handler call | `ToolExecutor` with timeout, bounded retry, duration and attempts |
| Secrets | Could appear in raw args/errors | Recursive key redaction and error token redaction |
| Model usage | Lost by provider response parsing | Recorded per request and aggregated per AgentLoop run |
| Token budget | No gate | Pre-request budget check with `*.stopped.token_budget` |
| Context | Could grow without bound | Deterministic compaction before every model request |
| Graph tools | Direct handler call | Same ToolExecutor contract as AgentLoop |
| Failure diagnostics | Generic tool failure | Separate `tool_argument_validation` and `tool_timeout` classes |
| Approval | Not available | Pluggable approval provider; deny-by-default when required |
| Untrusted content | Raw tool output | Guard envelope for AgentLoop; graph provenance for LLM templates |
| Cost | Token-only | Configurable estimate and aggregate report |
| Model routing | Single model | Versioned role-based routing with per-node observability |
| Routing decision | Intuition | Paired A/B with quality-first promotion gate |
| Promotion | Manual file edit | Named approver, append-only history, active pointer and rollback |
| Education quality | Generic QA only | Material-grounded benchmark with structure, terms, audience and safety checks |
| Retrieval | Whole-file material reads | Deterministic local BM25 chunks with citations and untrusted framing |
| Tool interoperability | Built-in tools only | MCP stdio discovery/calling behind external approval and same executor gate |
| Education multi-turn | One-shot graph execution | Learner memory, intent router, pedagogical policy, post-execution output review, online monitor, advisory teacher rubric and adaptive learner simulation |

## New event contract

Important JSONL events added in v0.9:

```json
{"type": "model.usage", "data": {"prompt_tokens": 331, "completion_tokens": 815, "total_tokens": 1146, "model_request_count": 1}}
{"type": "context.compacted", "data": {"before_messages": 22, "after_messages": 22, "before_chars": 76000, "after_chars": 21000}}
{"type": "tool.call.validation.failed", "data": {"tool": "fs_read", "errors": ["path is required"]}}
{"type": "tool.call.timeout", "data": {"tool": "http_get"}}
{"type": "tool.call.retry", "data": {"tool": "fs_read", "attempts": 2}}
{"type": "run.stopped.token_budget", "data": {"max_total_tokens": 4000}}
{"type": "tool.call.approval.denied", "data": {"tool": "fs_write", "approver": "console-user"}}
{"type": "tool.call.untrusted.wrapped", "data": {"tool": "fs_read"}}
{"type": "graph.tool.untrusted.marked", "data": {"state_paths": ["read_material.material"]}}
{"type": "graph.tool.untrusted.flagged", "data": {"flags": [{"name": "override_instructions_zh"}]}}
{"type": "graph.llm.started", "data": {"model_role": "planner", "model": "deepseek-v4-pro", "routing_source": "configs/model_routing.example.json"}}
```

`tool.call.finished` now contains:

```json
{
  "duration_seconds": 0.000168,
  "attempts": 1,
  "validation_passed": true
}
```

## Test matrix

Run:

```bash
cd /home/xhjia/agent-harness-lab/evo-harness
source .venv/bin/activate
pytest -q
```

v0.33 result: **179 passed**.

Additional real-model regression after the changes:

| Check | Result |
|---|---:|
| Education explanation graph | 1/1 passed; 11/11 checks |
| Education quiz graph | 1/1 passed; 12/12 checks |
| SQuAD 10-case smoke, agent mode | EM/F1 1.0000 / 1.0000 |
| HotpotQA 10-case smoke, agent mode | EM/F1 0.5000 / 0.7286 |
| HotpotQA 10-case smoke, naive_react mode | EM/F1 0.5000 / 0.7056; context read 10/10; format 10/10; 0 tool errors |
| HotpotQA evidence selection | 10/10 |
| HotpotQA tool errors | 0 |
| SQuAD untrusted wrapping | 10/10 evidence reads wrapped |
| HotpotQA untrusted wrapping | 12 guard events across 10 cases |
| Routed explanation graph | 1/1 passed; planner=`deepseek-v4-pro`, writer=`deepseek-flash` |
| Routed quiz graph | 1/1 passed; planner=`deepseek-v4-pro`, writer=`deepseek-flash` |
| Strong-planner A/B | rejected: same quality, +1,698 tokens and +17.84s avg duration |
| Concise-temp0 A/B | candidate for human review: same quality, -233 tokens, -0.46s avg duration |
| Promotion store tests | promote, hash guard, rollback and audit history covered |
| EduHarness-Bench v0.14 | 12/12 cases; 188/188 hard checks |
| RAG real graph run | `retrieve_material -> planner -> writer` completed |
| RSI real runs | 1 explanation candidate and 3 quiz candidates marked for human review |
| Tutor end-to-end smoke | RAG retrieve -> planner -> writer -> post-execution review completed; 2,622 tokens; review passed |
| Education episode benchmark | 3/3 episodes; 6/6 turns passed offline; output contract pass rate 1.0 |
| Education policy RSI demo | bounded candidate replayed; correctly rejected as tie without improvement |
| Retrieval diagnostics | query expansion, RRF fusion, required-term recall and term fallback tested |
| Teacher rubric smoke | real explanation passed hard review; teacher score 0.845; monitor score 0.893; 3,031 tokens |
| Learner simulator | adaptive explanation -> mastery-check path tested; cells quiz topically matched; failure path stops at learner frustration threshold |
| RAG retrieval benchmark | education corpus 5 cases: recall@3 1.0, term recall 1.0, exact top-1 0.8, MRR 0.9, citation metadata validity 1.0 |
| MCP bridge | stdio initialize/tools-list/tools-call tests; remote tool schema rejected before call; external approval required |
| Graph stability framework | repeated runs, pass@k, pass^k, consistency, duration/token stdev, unstable-case count |
| Education stability smoke | 2 cases x 5 runs: pass@5 1.0, pass^5 1.0, consistency 1.0, mean duration 13.4742s stdev 1.3423, mean tokens 3284.5 stdev 205.77 |
| Expanded RAG benchmark | 24 docs / 25 hard queries; expanded BM25 recall@3 1.0, exact top-1 0.92, MRR 0.9533; pure BM25 exact top-1 1.0, MRR 1.0 |
| Circuit breaker | opens after repeated tool failures, emits trace events, enters half-open after cooldown |
| Cost circuit | policy supports max_total_cost/cost_currency with pricing-known enforcement |
| Pedagogy primitives | BKT posterior updates, 5-level hint ladder with bottom-out signal, exact prerequisite mastery gate |
| Compaction fidelity | critical-entity retention rate, lost-entity list, `context.compaction.fidelity` event |
| Tutor benchmark alignment | seven task labels; solving and pedagogy are reported separately |
| Structured misconception | root cause, signals, remediation and active/resolved status |
| Delayed post-test | schedule, due-turn routing, retention and transfer results |
| Socratic mode | one-question-per-turn routing and question payload |
| Failure-injection regression | 10 cases cover missing material, invalid schema, hallucinated tool, bounded retry, in-doubt timeout, compaction, injection, approval denial, circuit breaker and loop detection |
| Idempotent execution | stable idempotency keys, effect store replay, external timeout becomes in_doubt |
| Loop reliability | same tool + normalized args warns then stops; volatile args excluded from signatures |
| Memory governance | term provenance/trust/status, conflict supersession, mastery last-confirmed time and 30-day decay |
| RSI promotion decision | two-dimensional matrix; partial quality improvement accepted only without case-level regression |
| Real routing promotion | concise-temp0 promoted after human review; quality 3/3 equal; tokens 8,740 -> 8,507; duration 12.1235 -> 11.6623s |
| RSI archive | evaluated policy snapshots plus append-only scores lineage |
| RSI red-team guards | non-editable fields, zero/min evidence gate, unsafe bounds and no-op patches rejected |
| Argument accuracy | filesystem tool arguments checked against expected material/output in graph eval |
| RAG freshness | changed, missing and unindexed corpus files detected by source hash |
| Independent safety gate | high-risk raw text short-circuits intent classification and routes to teacher escalation |
| Full education stability | 12 cases x 5: pass@5 1.0, pass^5 0.9167, one unstable case, zero tool errors |
| Stability-driven RSI | unstable pass^k cases can create bounded retrieval candidates; episode replay supports pass@k/pass^k |
| Same-surface RSI replay | graph stability candidates can be replayed on the same graph suite, currently limited to retrieval-consuming graphs |
| Mastery fidelity benchmark | 30 offline cases; illusory mastery 56.7% direct-answer vs 10.0% guided harness; immediate tradeoff -10 pt |
| Joint harness-policy benchmark | 30 offline cases; baseline/policy-only 56.7% illusory mastery, harness-only 80.0%, matched pair 10.0%; declarative replay, not neural training |

One quiz graph run initially failed `min_chars` at 348/350. The failure was
used as an eval-driven prompt regression: the writer prompt now explicitly
requires at least 350 grounded characters. The next run passed 12/12 checks.
This is a useful interview example because it shows evals changing
architecture/prompt policy instead of manually hiding a bad case.

The routed explanation graph run first failed `min_chars` at 297/300. The
writer prompt was updated to require at least 300 grounded characters. Its next
routed run passed 11/11 checks.

HotpotQA’s small v0.9 subset is all `hard` cases and is not directly comparable
to the earlier mixed 30-case baseline. It is a regression smoke test; the next
full benchmark should use the same 30-case deterministic subset before claiming
score improvement.

## Remaining production gaps

1. **Signed approvals**  
   Routing approvals are persisted and auditable but not cryptographically
   signed or integrated with an external approval service.
2. **Real price snapshots**  
   The loader is versioned, but repository examples intentionally do not carry
   live provider prices.
3. **Candidate skill/graph patches**  
   Routing promotion is complete first; the same gate should be generalized to
   prompt/skill patches.
4. **Semantic verifier at promotion gate**
   The teacher rubric is implemented for turn/episode observation, but it is
   not yet part of a human-approved promotion gate.
5. **Shadow routing**  
   Paired eval A/B is implemented. Production shadow traffic is not.
6. **Education cost/quality frontier**  
   The final benchmark improved quality from 7/12 to 12/12 but increased tokens
   from 33,951 to 40,833. The next optimization must reduce retries/completion
   length without weakening grounded-term checks.
7. **Retrieval evaluation**  
   recall@k, term recall, MRR and citation metadata validity are implemented on
   a small curated corpus. Embedding/hybrid comparison, large-corpus evaluation
   and unsupported-span rate remain.
8. **RSI patch scope**  
   Policy threshold replay is implemented; prompt, verifier and graph-structure
   candidates still need the same replay and approval contract.
9. **Tutoring execution benchmark**
   Static control-plane episodes and a deterministic adaptive simulator are
   implemented. A larger scored benchmark with real model output and calibrated
   student personas is still needed.
10. **Naive-ReAct and ablation benchmark volume**
    The baseline is implemented, but larger deterministic runs and component
    ablation measurements remain.
11. **MCP transport breadth**
    stdio is implemented. HTTP transport, reconnects and server lifecycle tests
    are not.
12. **Intent classifier**
    Deterministic router is testable but does not yet cover open-world phrasing.
13. **Historical replay volume**
    Current demo uses built-in episodes; recurring online traffic should build a
    larger replay pool before approving policy changes.
14. **Learner privacy**
    Profiles are local and memory events are append-only, but retention,
    export/deletion and guardian-consent workflows are not production-complete.
