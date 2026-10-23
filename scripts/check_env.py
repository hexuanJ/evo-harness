#!/usr/bin/env python3
import os
from pathlib import Path

checks = {
    "EVO_MODELS_DIR": "/data/xhjia/agent-harness-lab/models",
    "EVO_CACHE_DIR": "/data/xhjia/agent-harness-lab/caches",
    "EVO_DATASETS_DIR": "/data1/xhjia/agent-harness-lab/datasets",
    "EVO_LARGE_TMP_DIR": "/data/xhjia/agent-harness-lab/tmp",
}

print("EvoHarness storage check")
for key, default in checks.items():
    value = Path(os.environ.get(key, default))
    print(f"{key:24} {value} exists={value.exists()}")

if not os.environ.get("OPENAI_API_KEY"):
    print("OPENAI_API_KEY is not set; model calls will fail.")
else:
    print("OPENAI_API_KEY is set.")
