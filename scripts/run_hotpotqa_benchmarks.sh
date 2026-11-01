#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
source .venv/bin/activate

DATASET="${EVO_HOTPOTQA_DATASET:-/data/xhjia/agent-harness-lab/datasets/hotpotqa/distractor/validation.parquet}"
BENCH_ROOT="${EVO_BENCH_ROOT:-/data/xhjia/agent-harness-lab/tmp/evo-harness/hotpotqa}"
LIMIT="${EVO_BENCH_LIMIT:-30}"

echo "Running HotpotQA direct baseline: n=${LIMIT}"
evo-harness benchmark hotpotqa \
  --mode direct \
  --limit "$LIMIT" \
  --max-steps 4 \
  --dataset "$DATASET" \
  --benchmark-root "$BENCH_ROOT/direct"

echo "Running EvoHarness agent mode: n=${LIMIT}"
evo-harness benchmark hotpotqa \
  --mode agent \
  --limit "$LIMIT" \
  --max-steps 6 \
  --dataset "$DATASET" \
  --benchmark-root "$BENCH_ROOT/agent"
