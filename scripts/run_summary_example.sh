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

.venv/bin/evo-harness run "请阅读 workspace/notes/report_source.md，总结五个核心设计原则。每个原则一行，格式为：1. 原则：一句话解释。最后将完整中文总结写入 workspace/output/summary.md。" --workspace ./workspace
