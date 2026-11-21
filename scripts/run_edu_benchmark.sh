#!/usr/bin/env bash
set -euo pipefail

ROUTING="${ROUTING:-configs/model_routing.concise.json}"
EVALS_DIR="${EVALS_DIR:-evals/edu_benchmark}"
REPORTS_DIR="${REPORTS_DIR:-.evo/edu_benchmark/latest}"
REPEATS="${REPEATS:-1}"
ABLATE="${ABLATE:-}"
ABLATE_ARGS=()
if [[ -n "$ABLATE" ]]; then
  for item in ${ABLATE//,/ }; do
    ABLATE_ARGS+=(--ablate "$item")
  done
fi


evo-harness graph eval run \
  --graph edu.explain-concept.graph \
  --model-routing "$ROUTING" \
  --evals-dir "$EVALS_DIR" \
  --reports-dir "$REPORTS_DIR/explain" \
  --limit "${EXPLAIN_LIMIT:-8}" \
  --repeats "$REPEATS" "${ABLATE_ARGS[@]}"

evo-harness graph eval run \
  --graph edu.generate-quiz.graph \
  --model-routing "$ROUTING" \
  --evals-dir "$EVALS_DIR" \
  --reports-dir "$REPORTS_DIR/quiz" \
  --limit "${QUIZ_LIMIT:-4}" \
  --repeats "$REPEATS" "${ABLATE_ARGS[@]}"
