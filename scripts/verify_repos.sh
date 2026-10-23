#!/usr/bin/env bash
set -euo pipefail

VENDOR="${EVO_VENDOR_DIR:-$HOME/agent-harness-lab/vendor}"
printf '%-30s %12s %s\n' REPO FILES TYPE
for dir in "$VENDOR"/*; do
  [ -d "$dir" ] || continue
  name=$(basename "$dir")
  files=$(find "$dir" -type f | wc -l)
  if [ -d "$dir/.git" ]; then kind=git; else kind=snapshot; fi
  printf '%-30s %12s %s\n' "$name" "$files" "$kind"
done
