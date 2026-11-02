# Routing Promotion Gate

Routing A/B is evidence, not deployment.  v0.13 adds the missing operational
layer: a human-approved promotion store with rollback metadata and hash guards.

## Lifecycle

```text
routing-ab report
  -> candidate_for_promotion_after_human_review
  -> named human approver + review reason
  -> validate report decision, winner and variant
  -> validate raw + canonical config hashes
  -> append-only history record
  -> atomic active pointer update
  -> graph can opt into the active pointer
  -> rollback uses the previous snapshot
```

## Storage

Default root:

```text
.evo/routing_promotions
```

Files:

```text
<graph>.active.json       current routing pointer
<graph>.history.jsonl     append-only promote/rollback audit history
```

The active pointer records:

- graph id;
- action (`promote` or `rollback`);
- routing file path;
- raw SHA-256;
- canonical/semantic SHA-256;
- config schema version;
- promotion id;
- experiment id and report path;
- experiment report SHA-256;
- winning variant;
- named approver;
- review reason;
- previous active snapshot.

## Commands

Inspect:

```bash
evo-harness graph routing status \
  --graph edu.explain-concept.graph
```

Promote an A/B winner after human review:

```bash
evo-harness graph routing promote \
  --graph edu.explain-concept.graph \
  --report .evo/routing_ab/<experiment_id>.json \
  --variant concise-temp0 \
  --approver "alice" \
  --reason "3/3 eval pass; fewer tokens; reviewed output samples" \
  --confirm
```

Run with the promoted route:

```bash
evo-harness graph run \
  --graph edu.explain-concept.graph \
  --use-active-routing
```

Roll back:

```bash
evo-harness graph routing rollback \
  --graph edu.explain-concept.graph \
  --approver "oncall" \
  --reason "incident-123: restore known-good route" \
  --confirm
```

## Safety rules

1. Only `candidate_for_promotion_after_human_review` can promote.
2. The promoted variant must equal `recommended_variant`.
3. The winning variant must point to a routing file.
4. `--confirm` is required; omission is a hard error.
5. Anonymous approvers and empty review reasons are rejected.
6. The experiment report bytes are hashed before promotion.
7. The routing file raw hash catches accidental edits.
8. The canonical/semantic hash catches semantic changes even if a pointer's raw
   hash was tampered with.
9. An active pointer equal to the candidate hash is rejected.
10. Rollback denies if the previous config file or semantic hash changed.
11. History is append-only; the active pointer is updated atomically.

## Promotion is still not auto-deployment

The store proves:

```text
what experiment
what config
who approved
why
what was active before
how to roll back
```

It does not replace:

- a larger eval set before production;
- shadow traffic;
- runtime alerting;
- organizational approval policy;
- semantic teaching-quality review.
