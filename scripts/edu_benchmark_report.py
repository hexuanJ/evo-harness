#!/usr/bin/env python
import argparse
import glob
import json
from pathlib import Path

from evo_harness.edu_benchmark import render_edu_benchmark, save_edu_benchmark, summarize_edu_benchmark

parser = argparse.ArgumentParser()
parser.add_argument(
    "patterns",
    nargs="+",
    help="Glob pattern(s) for graph eval report JSON files",
)
parser.add_argument(
    "--output-dir",
    default=".evo/edu_benchmark/summaries",
)
args = parser.parse_args()

rows = []
seen = set()
for pattern in args.patterns:
    for path in sorted(glob.glob(pattern)):
        resolved = Path(path).resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        value = json.loads(resolved.read_text(encoding="utf-8"))
        if "case_id" in value:
            rows.append(value)

summary = summarize_edu_benchmark(rows)
print(render_edu_benchmark(summary))
json_path, md_path = save_edu_benchmark(summary, Path(args.output_dir))
print(f"JSON report: {json_path}")
print(f"Markdown report: {md_path}")
