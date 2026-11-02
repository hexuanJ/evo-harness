# Routing Experiments

These are paired A/B runs over `edu.explain-concept.graph`. Each arm uses an
isolated workspace per case. Quality is ranked before token/cost efficiency.
The reports referenced below are generated locally under `.evo/routing_ab/`;
runtime artifacts are not committed.

## Experiment 1: strong planner versus default

- Experiment ID: `54488133a05a44a6a25380e57e9026a8`
- Cases: 3
- Baseline: runtime default (`deepseek-flash`)
- Candidate: `planner=deepseek-v4-pro`, `writer=deepseek-flash`

| Arm | Pass Rate | Checks | Tokens | Avg Duration |
|---|---:|---:|---:|---:|
| default-single-model | 1.0000 | 33/33 | 9,832 | 15.52s |
| strong-planner-routing | 1.0000 | 33/33 | 11,530 | 33.35s |

Decision:

```text
do not adopt strong-planner-routing
basis: equal quality, more total tokens, much higher average duration
```

This rejected an intuitively attractive “use a stronger planner” change. Under
the current education graph and deterministic verifier set, the stronger planner
did not increase business-check quality; it made the downstream writer produce
more tokens and made the graph slower.

## Experiment 2: concise grounding prompt plus zero-temperature routing

- Experiment ID: `52045f3e07be460f8564f05b12d8a34b`
- Cases: 3
- Baseline: default model temperature (`default-temp02`)
- Candidate: `configs/model_routing.concise.json`
- Prompt change: final answer constrained to 300–650 characters, no padding

| Arm | Pass Rate | Checks | Tokens | Avg Duration |
|---|---:|---:|---:|---:|
| default-temp02 | 1.0000 | 33/33 | 8,740 | 12.12s |
| concise-temp0 | 1.0000 | 33/33 | 8,507 | 11.66s |

Case-level results:

| Case | Baseline Chars | Candidate Chars | Baseline Tokens | Candidate Tokens | Winner |
|---|---:|---:|---:|---:|---|
| explain-001 | 516 | 449 | 2,694 | 2,485 | candidate |
| explain-002 | 410 | 407 | 2,441 | 3,361 | baseline |
| explain-003 | 565 | 489 | 3,605 | 2,661 | candidate |

Decision:

```text
candidate_for_promotion_after_human_review
basis: equal quality, fewer total tokens
delta: -233 total tokens (-2.67%), -0.46s average duration (-3.80%)
```

This is a small but reproducible direction, not a universal claim. The next
step should repeat the experiment after changing any prompt or routing config.

## What changed after the experiments

1. Added `RoutingExperiment`, paired case comparison and persisted JSON/Markdown.
2. Added `graph eval routing-ab` CLI.
3. Added `configs/model_routing.concise.json`.
4. Added a grounded length window to the education explanation writer.
5. Kept quality as the primary metric and only used token/cost as a tie-breaker.
6. Made cost-aware tie-breaking possible only when all arms have known prices in
   the same currency; otherwise token totals are used.
7. Added a promotion store so `candidate_for_promotion_after_human_review`
   requires named approval, config hashes and rollback metadata before becoming
   active.
