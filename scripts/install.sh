#!/usr/bin/env bash
set -euo pipefail

ROOT="${EVO_HOME:-$HOME/agent-harness-lab/evo-harness}"
cd "$ROOT"

python3 -m venv .venv
source .venv/bin/activate
pip install -U pip
pip install -e '.[dev]'

echo
echo "安装完成。运行："
echo "  source $ROOT/.venv/bin/activate"
echo "  evo-harness --help"
