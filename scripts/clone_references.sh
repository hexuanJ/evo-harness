#!/usr/bin/env bash
set -euo pipefail

ROOT="${EVO_HOME:-$HOME/agent-harness-lab}"
VENDOR="$ROOT/vendor"

mkdir -p "$VENDOR"
cd "$VENDOR"

clone() {
  local url="$1"
  local dir="$2"

  if [ -d "$dir/.git" ]; then
    echo "[skip] $dir already exists"
  else
    echo "[clone] $dir"
    git clone --depth=1 --single-branch --filter=blob:none "$url" "$dir"
  fi
}

clone https://github.com/badlogic/pi-mono.git pi-mono
clone https://github.com/deepseek-ai/deepseek-harness.git deepseek-harness
clone https://github.com/bytedance/deer-flow.git deer-flow
clone https://github.com/langchain-ai/deepagents.git deepagents
clone https://github.com/crewAIInc/crewAI.git crewAI
clone https://github.com/BerriAI/self-improving-agent.git self-improving-agent
clone https://github.com/jennyzzt/dgm.git dgm
clone https://github.com/AI4Finance-Foundation/FinRobot.git FinRobot
clone https://github.com/assafelovic/gpt-researcher.git gpt-researcher

echo "参考仓库已克隆到：$VENDOR"
