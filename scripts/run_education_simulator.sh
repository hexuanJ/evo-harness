#!/usr/bin/env bash
set -euo pipefail

LEARNER_ID="${LEARNER_ID:-student-cells-sim-001}"
CONCEPT="${CONCEPT:-细胞}"
MISCONCEPTION="${MISCONCEPTION:-动物细胞也有细胞壁和叶绿体}"
GRADE_BAND="${GRADE_BAND:-初中生}"
GOAL="${GOAL:-理解细胞结构并纠正常见误解}"
ROUTING="${ROUTING:-configs/model_routing.concise.json}"
INDEX_PATH="${INDEX_PATH:-./workspace/.evo/rag_index.json}"
PROFILE_ROOT="${PROFILE_ROOT:-./workspace/.evo/education_simulations/profiles}"
MONITOR_ROOT="${MONITOR_ROOT:-./workspace/.evo/education_simulations/monitor}"
REPORTS_DIR="${REPORTS_DIR:-.evo/education_simulations/$(date +%Y%m%d)}"

if [ -f "$(dirname "$0")/../.venv/bin/activate" ]; then
  # shellcheck disable=SC1091
  source "$(dirname "$0")/../.venv/bin/activate"
fi

evo-harness rag ingest --index-path "$INDEX_PATH" >/dev/null

evo-harness tutor simulate \
  --learner-id "$LEARNER_ID" \
  --concept "$CONCEPT" \
  --misconception "$MISCONCEPTION" \
  --grade-band "$GRADE_BAND" \
  --goal "$GOAL" \
  --required-term 细胞膜 \
  --required-term 细胞核 \
  --index-path "$INDEX_PATH" \
  --profile-root "$PROFILE_ROOT" \
  --monitor-root "$MONITOR_ROOT" \
  --reports-dir "$REPORTS_DIR" \
  --model-routing "$ROUTING" \
  --execute-graph "$@"
