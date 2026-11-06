"""Aggregate EduHarness-Bench graph eval reports into one benchmark report."""

from __future__ import annotations

import json
import time
import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable


@dataclass
class EduBenchmarkSummary:
    benchmark_id: str
    report_count: int
    passed_count: int
    failed_count: int
    pass_rate: float
    passed_checks: int
    total_checks: int
    check_pass_rate: float
    total_tokens: int
    total_duration_seconds: float
    average_duration_seconds: float
    groups: dict[str, dict[str, dict[str, Any]]]
    model_usage: dict[str, dict[str, int]]
    verifier_failures: dict[str, int]
    cases: list[dict[str, Any]]
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _empty_usage() -> dict[str, int]:
    return {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "model_request_count": 0,
        "node_runs": 0,
    }


def _rate(value: float, total: float) -> float:
    return value / total if total else 0.0


def summarize_edu_benchmark(reports: Iterable[dict[str, Any]]) -> EduBenchmarkSummary:
    rows = list(reports)
    if not rows:
        raise ValueError("no EduHarness-Bench reports provided")

    passed_count = sum(bool(row.get("passed")) for row in rows)
    passed_checks = sum(int(row.get("passed_checks", 0)) for row in rows)
    total_checks = sum(int(row.get("total_checks", 0)) for row in rows)
    total_tokens = sum(
        int(row.get("total_usage", {}).get("total_tokens", 0)) for row in rows
    )
    durations = [float(row.get("duration_seconds", 0)) for row in rows]
    group_values: dict[str, dict[str, dict[str, Any]]] = defaultdict(
        lambda: defaultdict(
            lambda: {
                "cases": 0,
                "passed": 0,
                "passed_checks": 0,
                "total_checks": 0,
                "total_tokens": 0,
                "duration_seconds": 0.0,
            }
        )
    )
    model_usage: dict[str, dict[str, int]] = defaultdict(_empty_usage)
    verifier_failures: dict[str, int] = defaultdict(int)
    cases: list[dict[str, Any]] = []

    for row in sorted(rows, key=lambda item: str(item.get("case_id", ""))):
        tags = row.get("tags", {})
        for group_name, tag_value in tags.items():
            stat = group_values[group_name][str(tag_value)]
            stat["cases"] += 1
            stat["passed"] += int(bool(row.get("passed")))
            stat["passed_checks"] += int(row.get("passed_checks", 0))
            stat["total_checks"] += int(row.get("total_checks", 0))
            stat["total_tokens"] += int(
                row.get("total_usage", {}).get("total_tokens", 0)
            )
            stat["duration_seconds"] += float(row.get("duration_seconds", 0))

        node_models = row.get("node_models", {})
        node_usage = row.get("node_usage", {})
        for node, model in node_models.items():
            usage = node_usage.get(node, {})
            stat = model_usage[str(model)]
            stat["prompt_tokens"] += int(usage.get("prompt_tokens", 0))
            stat["completion_tokens"] += int(usage.get("completion_tokens", 0))
            stat["total_tokens"] += int(usage.get("total_tokens", 0))
            stat["model_request_count"] += int(usage.get("model_request_count", 0))
            stat["node_runs"] += 1

        for check in row.get("verifications", []):
            if not check.get("passed"):
                verifier_failures[str(check.get("name", "unknown"))] += 1

        cases.append(
            {
                "case_id": row.get("case_id"),
                "graph_id": row.get("graph_id"),
                "passed": bool(row.get("passed")),
                "passed_checks": row.get("passed_checks", 0),
                "total_checks": row.get("total_checks", 0),
                "duration_seconds": row.get("duration_seconds", 0),
                "total_tokens": row.get("total_usage", {}).get("total_tokens", 0),
                "tags": tags,
                "verifier_failures": [
                    {
                        "name": check.get("name"),
                        "details": check.get("details"),
                    }
                    for check in row.get("verifications", [])
                    if not check.get("passed")
                ],
            }
        )

    for group in group_values.values():
        for stat in group.values():
            stat["pass_rate"] = _rate(stat["passed"], stat["cases"])
            stat["check_pass_rate"] = _rate(
                stat["passed_checks"],
                stat["total_checks"],
            )

    return EduBenchmarkSummary(
        benchmark_id=uuid.uuid4().hex,
        report_count=len(rows),
        passed_count=passed_count,
        failed_count=len(rows) - passed_count,
        pass_rate=_rate(passed_count, len(rows)),
        passed_checks=passed_checks,
        total_checks=total_checks,
        check_pass_rate=_rate(passed_checks, total_checks),
        total_tokens=total_tokens,
        total_duration_seconds=round(sum(durations), 6),
        average_duration_seconds=round(sum(durations) / len(durations), 6),
        groups=dict(group_values),
        model_usage=dict(model_usage),
        verifier_failures=dict(verifier_failures),
        cases=cases,
    )


def render_edu_benchmark(summary: EduBenchmarkSummary) -> str:
    lines = [
        "# EduHarness-Bench Report",
        "",
        f"- Benchmark: `{summary.benchmark_id}`",
        f"- Cases: `{summary.report_count}`",
        f"- Passed: `{summary.passed_count}`",
        f"- Failed: `{summary.failed_count}`",
        f"- Case pass rate: `{summary.pass_rate:.4f}`",
        f"- Hard checks: `{summary.passed_checks}/{summary.total_checks}` "
        f"({summary.check_pass_rate:.4f})",
        f"- Total tokens: `{summary.total_tokens}`",
        f"- Total duration: `{summary.total_duration_seconds:.2f}s`",
        f"- Average duration: `{summary.average_duration_seconds:.2f}s`",
        "",
        "## Model Usage",
        "",
        "| Model | Node Runs | Requests | Prompt | Completion | Total |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for model in sorted(summary.model_usage):
        usage = summary.model_usage[model]
        lines.append(
            f"| `{model}` | {usage['node_runs']} | "
            f"{usage['model_request_count']} | {usage['prompt_tokens']} | "
            f"{usage['completion_tokens']} | {usage['total_tokens']} |"
        )

    for group_name, values in sorted(summary.groups.items()):
        lines.extend(
            [
                "",
                f"## By {group_name.title()}",
                "",
                "| Value | Cases | Passed | Check Rate | Tokens | Duration |",
                "|---|---:|---:|---:|---:|---:|",
            ]
        )
        for value in sorted(values):
            stat = values[value]
            lines.append(
                f"| `{value}` | {stat['cases']} | {stat['passed']} | "
                f"{stat['check_pass_rate']:.4f} | {stat['total_tokens']} | "
                f"{stat['duration_seconds']:.2f}s |"
            )

    if summary.verifier_failures:
        lines.extend(
            [
                "",
                "## Failed Checks",
                "",
                "| Check | Failures |",
                "|---|---:|",
            ]
        )
        for name in sorted(summary.verifier_failures):
            lines.append(f"| `{name}` | {summary.verifier_failures[name]} |")

    lines.extend(
        [
            "",
            "## Cases",
            "",
            "| Case | Result | Checks | Tokens | Duration |",
            "|---|---|---:|---:|---:|",
        ]
    )
    for case in summary.cases:
        result = "PASS" if case["passed"] else "FAIL"
        lines.append(
            f"| `{case['case_id']}` | {result} | "
            f"{case['passed_checks']}/{case['total_checks']} | "
            f"{case['total_tokens']} | {case['duration_seconds']:.2f}s |"
        )
    return "\n".join(lines) + "\n"


def save_edu_benchmark(
    summary: EduBenchmarkSummary,
    root: Path,
) -> tuple[Path, Path]:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    json_path = root / f"{summary.benchmark_id}.json"
    md_path = root / f"{summary.benchmark_id}.md"
    json_path.write_text(
        json.dumps(summary.to_dict(), ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    md_path.write_text(render_edu_benchmark(summary), encoding="utf-8")
    return json_path, md_path
