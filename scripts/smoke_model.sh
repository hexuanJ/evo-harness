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

echo "Provider: ${OPENAI_BASE_URL}"
echo "Model: ${EVO_MODEL}"
.venv/bin/evo-harness run "Please answer with exactly one word: pong" --workspace ./workspace
