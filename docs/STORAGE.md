# Storage policy

## System disk

Use for normal code and small text assets:

```text
/home/xhjia/agent-harness-lab/evo-harness
/home/xhjia/agent-harness-lab/vendor
```

## Data disks

Use for large assets only:

```text
/data/xhjia/agent-harness-lab/models
/data/xhjia/agent-harness-lab/caches
/data/xhjia/agent-harness-lab/tmp
/data1/xhjia/agent-harness-lab/datasets
/data1/xhjia/agent-harness-lab/caches
```

Recommended mapping:

- Model weights: `/data/xhjia/agent-harness-lab/models`
- Vector/search/cache indexes: `/data/xhjia/agent-harness-lab/caches`
- Download caches and temporary archives: `/data/xhjia/agent-harness-lab/tmp`
- Datasets and bulk data: `/data1/xhjia/agent-harness-lab/datasets`

Incomplete clones are preserved under:

```text
/data/xhjia/agent-harness-lab/tmp/incomplete-clones
```
