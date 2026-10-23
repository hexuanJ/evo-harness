#!/usr/bin/env bash
set -euo pipefail

DOWNLOADS=/data/xhjia/agent-harness-lab/tmp/downloads
VENDOR="$HOME/agent-harness-lab/vendor"
STAMP=$(date +%Y%m%d-%H%M%S)
mkdir -p "$DOWNLOADS/incomplete" "$VENDOR"

if [ -d "$VENDOR/crewAI" ]; then
  echo "crewAI already exists"
  exit 0
fi

if [ -f "$DOWNLOADS/crewAI-main.tar.gz" ]; then
  mv "$DOWNLOADS/crewAI-main.tar.gz" "$DOWNLOADS/incomplete/crewAI-main.$STAMP.tar.gz"
fi

curl -fL \
  --retry 10 \
  --retry-all-errors \
  --retry-delay 3 \
  --connect-timeout 20 \
  --max-time 900 \
  -o "$DOWNLOADS/crewAI-main.tar.gz" \
  https://codeload.github.com/crewAIInc/crewAI/tar.gz/refs/heads/main

tar -tzf "$DOWNLOADS/crewAI-main.tar.gz" >/dev/null

cd "$VENDOR"
tar -xzf "$DOWNLOADS/crewAI-main.tar.gz"
mv crewAI-main crewAI

echo "crewAI restored:"
find crewAI -type f | wc -l
