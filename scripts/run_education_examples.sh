#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ ! -f .env ]; then
  echo ".env not found"
  exit 1
fi

set -a
source .env
set +a

echo "=== Explain concept ==="
.venv/bin/evo-harness run \
  --skill edu.explain-concept \
  --input 'concept=光合作用' \
  --input 'audience=初中生' \
  --workspace ./workspace

echo
echo "=== Generate quiz ==="
.venv/bin/evo-harness run \
  --skill edu.generate-quiz \
  --input 'topic=光合作用' \
  --input 'audience=初中生' \
  --input 'question_count=2' \
  --workspace ./workspace
