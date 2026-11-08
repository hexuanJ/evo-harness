# Safe Self-Improvement Module

EvoHarness v0.15 adds a controlled RSI-style loop.  It is deliberately **not**
recursive source-code self-modification.

## Lifecycle

```text
failed graph eval report
-> narrow candidate patch proposal
-> isolated workspace re-evaluation
-> quality-first comparison
-> candidate_for_promotion_after_human_review
-> named human approval
-> active patch pointer
```

## Supported candidate

v0.15 supports one safe operation:

```json
{
  "operation": "merge_focus_terms",
  "patch": {
    "focus_terms": ["约分"]
  }
}
```

The patch can only merge focus terms into a matching graph/case input.  It
cannot rewrite prompts, source code, policies or routing files.

## Commands

```bash
evo-harness rsi propose '.evo/edu_benchmark/*/*.json'
evo-harness rsi run \
  --graph edu.explain-concept.graph \
  '.evo/edu_benchmark/*/*.json' \
  --model-routing configs/model_routing.concise.json
evo-harness rsi status
evo-harness rsi approve <proposal_id> \
  --approver alice \
  --reason 'candidate fixes missing grounded term' \
  --confirm
```

## Safety rules

1. Candidate patches run in an isolated cloned workspace.
2. Only a passing candidate with no quality regression can be marked for review.
3. Approval requires a named approver, reason and explicit `--confirm`.
4. Candidate report and patch are hashed.
5. Proposals and approvals are append-only.
6. Approved active patches store the exact patch and report hash.
7. No patch becomes active automatically.
