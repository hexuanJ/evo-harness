# Production Readiness

## Current control surfaces

| Area | v0.8 behavior | v0.9 behavior |
|---|---|---|
| Tool schema | Exposed to model, manually trusted | Enforced before handler execution |
| Tool execution | Direct handler call | `ToolExecutor` with timeout, bounded retry, duration and attempts |
| Secrets | Could appear in raw args/errors | Recursive key redaction and error token redaction |
| Model usage | Lost by provider response parsing | Recorded per request and aggregated per AgentLoop run |
| Token budget | No gate | Pre-request budget check with `*.stopped.token_budget` |
| Context | Could grow without bound | Deterministic compaction before every model request |
| Graph tools | Direct handler call | Same ToolExecutor contract as AgentLoop |
| Failure diagnostics | Generic tool failure | Separate `tool_argument_validation` and `tool_timeout` classes |

## New event contract

Important JSONL events added in v0.9:

```json
{"type": "model.usage", "data": {"prompt_tokens": 331, "completion_tokens": 815, "total_tokens": 1146, "model_request_count": 1}}
{"type": "context.compacted", "data": {"before_messages": 22, "after_messages": 22, "before_chars": 76000, "after_chars": 21000}}
{"type": "tool.call.validation.failed", "data": {"tool": "fs_read", "errors": ["path is required"]}}
{"type": "tool.call.timeout", "data": {"tool": "http_get"}}
{"type": "tool.call.retry", "data": {"tool": "fs_read", "attempts": 2}}
{"type": "run.stopped.token_budget", "data": {"max_total_tokens": 4000}}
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

v0.9 result: **46 passed**.

Additional real-model regression after the changes:

| Check | Result |
|---|---:|
| Education explanation graph | 1/1 passed; 11/11 checks |
| Education quiz graph | 1/1 passed; 12/12 checks |
| SQuAD 10-case smoke, agent mode | EM/F1 1.0000 / 1.0000 |
| HotpotQA 10-case smoke, agent mode | EM/F1 0.5000 / 0.7286 |
| HotpotQA evidence selection | 10/10 |
| HotpotQA tool errors | 0 |

HotpotQA’s small v0.9 subset is all `hard` cases and is not directly comparable
to the earlier mixed 30-case baseline. It is a regression smoke test; the next
full benchmark should use the same 30-case deterministic subset before claiming
score improvement.

## Remaining production gaps

1. **Human approval plane**  
   `fs_write` and `http_get` are policy-gated but not yet subject to an
   interactive approval decision.
2. **Untrusted-data guard**  
   File/web content still needs explicit `data` framing to reduce prompt
   injection risk.
3. **Cost table**  
   We store tokens but do not yet price per model/provider.
4. **Model routing**  
   Graph nodes cannot yet declare separate cheap/strong models.
5. **Promotion gate**  
   Candidate skill/graph patches should require eval-pass approval before
   becoming active versions.
