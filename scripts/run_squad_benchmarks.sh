#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
source .venv/bin/activate

DATASET="${EVO_SQUAD_DATASET:-/data/xhjia/agent-harness-lab/datasets/squad/plain_text/validation.parquet}"
BENCH_ROOT="${EVO_BENCH_ROOT:-/data/xhjia/agent-harness-lab/tmp/evo-harness/squad}"
LIMIT="${EVO_BENCH_LIMIT:-50}"

echo "Running SQuAD direct baseline: n=${LIMIT}"
evo-harness benchmark squad \
  --mode direct \
  --limit "$LIMIT" \
  --order hash \
  --max-steps 4 \
  --dataset "$DATASET" \
  --benchmark-root "$BENCH_ROOT/direct"

echo "Running EvoHarness agent mode: n=${LIMIT}"
evo-harness benchmark squad \
  --mode agent \
  --limit "$LIMIT" \
  --order hash \
  --max-steps 4 \
  --dataset "$DATASET" \
  --benchmark-root "$BENCH_ROOT/agent"
