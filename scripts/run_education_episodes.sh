#!/usr/bin/env bash
set -euo pipefail

ROUTING="${ROUTING:-configs/model_routing.concise.json}"
REPORTS_DIR="${REPORTS_DIR:-.evo/education_episodes/$(date +%Y%m%d)}"
PROFILE_ROOT="${PROFILE_ROOT:-./workspace/.evo/education_episodes/profiles}"
MONITOR_ROOT="${MONITOR_ROOT:-./workspace/.evo/education_episodes/monitor}"
INDEX_PATH="${INDEX_PATH:-./workspace/.evo/rag_index.json}"

evo-harness rag ingest --index-path "$INDEX_PATH"

for spec in evals/education_episodes/*.json; do
  echo "[episode] $spec"
  evo-harness tutor episode \
    --spec "$spec" \
    --index-path "$INDEX_PATH" \
    --profile-root "$PROFILE_ROOT" \
    --monitor-root "$MONITOR_ROOT" \
    --reports-dir "$REPORTS_DIR"
done
