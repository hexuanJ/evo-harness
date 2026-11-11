"""Repeated-run stability metrics for graph eval reports.

Single-run accuracy says whether a system can solve a task.  pass^k says
whether it can solve it reliably.  This module aggregates persisted
GraphEvalReport JSON files without changing the scorer.
"""

from __future__ import annotations

import json
import statistics
import time
import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class StabilityCase:
    case_id: str
    graph_id: str
    repeats: int
    passed_repeats: int
    all_pass: bool
    any_pass: bool
    consistency: float
    check_pass_rate: float
    mean_duration: float
    duration_stdev: float
    mean_tokens: int
    token_stdev: float
    mean_tool_errors: float
    unstable: bool
    run_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class StabilityReport:
    report_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: float = field(default_factory=time.time)
    source_dir: str = ""
    requested_k: int = 0
    observed_k: int = 0
    case_count: int = 0
    complete_case_count: int = 0
    single_pass_rate: float = 0.0
    pass_at_k: float = 0.0
    pass_hat_k: float = 0.0
    all_pass_rate: float = 0.0
    any_pass_rate: float = 0.0
    consistency_rate: float = 0.0
    unstable_case_count: int = 0
    mean_duration: float = 0.0
    duration_stdev: float = 0.0
    mean_tokens: float = 0.0
    token_stdev: float = 0.0
    mean_tool_errors: float = 0.0
    cases: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_graph_eval_reports_for_stability(root: str | Path) -> list[dict[str, Any]]:
    root_path = Path(root)
    paths = sorted(root_path.glob("**/*.json")) if root_path.exists() else []
    reports: list[dict[str, Any]] = []
    for path in paths:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if {"case_id", "run_id", "passed"}.issubset(value):
            reports.append(value)
    if not reports:
        raise ValueError(f"no graph eval reports found under: {root_path}")
    return reports


def _values(reports: list[dict[str, Any]], key: str) -> list[float]:
    values: list[float] = []
    for report in reports:
        value = report.get(key)
        if isinstance(value, int | float):
            values.append(float(value))
    return values


def summarize_stability(
    reports: list[dict[str, Any]],
    *,
    requested_k: int | None = None,
    source_dir: str | Path = "",
) -> StabilityReport:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for report in reports:
        grouped[str(report["case_id"])].append(report)

    ks = {len(items) for items in grouped.values()}
    observed_k = min(ks) if ks else 0
    k = requested_k or observed_k
    if k < 1:
        raise ValueError("k must be >= 1")

    complete_groups = {name: items[:k] for name, items in grouped.items() if len(items) >= k}
    if not complete_groups:
        raise ValueError(
            f"no case has at least {k} repeats; observed repeat counts="
            f"{sorted(ks)}"
        )

    cases: list[StabilityCase] = []
    for case_id, items in sorted(complete_groups.items()):
        passed = [bool(item.get("passed", False)) for item in items]
        passed_repeats = sum(passed)
        durations = _values(items, "duration_seconds")
        token_reports = []
        tool_errors = []
        for item in items:
            usage = item.get("total_usage", {})
            token_reports.append(
                float(usage.get("total_tokens", 0))
                if isinstance(usage, dict)
                else 0.0
            )
            tool_errors.append(float(item.get("tool_errors", 0)))
        mean_duration = statistics.mean(durations)
        mean_tokens = statistics.mean(token_reports)
        cases.append(
            StabilityCase(
                case_id=case_id,
                graph_id=str(items[0].get("graph_id", "")),
                repeats=k,
                passed_repeats=passed_repeats,
                all_pass=all(passed),
                any_pass=any(passed),
                consistency=round(max(passed_repeats, k - passed_repeats) / k, 6),
                check_pass_rate=round(
                    sum(
                        float(item.get("passed_checks", 0))
                        / max(1, int(item.get("total_checks", 0)))
                        for item in items
                    )
                    / len(items),
                    6,
                ),
                mean_duration=round(mean_duration, 6),
                duration_stdev=round(
                    statistics.stdev(durations) if len(durations) > 1 else 0.0,
                    6,
                ),
                mean_tokens=round(mean_tokens),
                token_stdev=round(
                    statistics.stdev(token_reports)
                    if len(token_reports) > 1
                    else 0.0,
                    2,
                ),
                mean_tool_errors=round(statistics.mean(tool_errors), 6),
                unstable=0 < passed_repeats < k,
                run_ids=[str(item.get("run_id", "")) for item in items],
            )
        )

    single_pass_rate = (
        sum(item.passed_repeats for item in cases)
        / sum(item.repeats for item in cases)
    )
    all_pass_rate = sum(item.all_pass for item in cases) / len(cases)
    any_pass_rate = sum(item.any_pass for item in cases) / len(cases)
    consistency_rate = sum(item.consistency for item in cases) / len(cases)
    durations = [item.mean_duration for item in cases]
    tokens = [float(item.mean_tokens) for item in cases]
    # pass^k is the strict reliability metric: every one of k repeats passes.
    # pass@k is the upper-bound capability metric: at least one repeat passes.
    return StabilityReport(
        source_dir=str(source_dir),
        requested_k=k,
        observed_k=observed_k,
        case_count=len(grouped),
        complete_case_count=len(cases),
        single_pass_rate=round(single_pass_rate, 6),
        pass_at_k=round(any_pass_rate, 6),
        pass_hat_k=round(all_pass_rate, 6),
        all_pass_rate=round(all_pass_rate, 6),
        any_pass_rate=round(any_pass_rate, 6),
        consistency_rate=round(consistency_rate, 6),
        unstable_case_count=sum(item.unstable for item in cases),
        mean_duration=round(statistics.mean(durations), 6),
        duration_stdev=round(
            statistics.stdev(durations) if len(durations) > 1 else 0.0,
            6,
        ),
        mean_tokens=round(statistics.mean(tokens), 2),
        token_stdev=round(
            statistics.stdev(tokens) if len(tokens) > 1 else 0.0,
            2,
        ),
        mean_tool_errors=round(
            sum(item.mean_tool_errors for item in cases) / len(cases),
            6,
        ),
        cases=[item.to_dict() for item in cases],
    )


def analyze_stability(
    *,
    reports_dir: str | Path,
    k: int | None = None,
) -> StabilityReport:
    reports = load_graph_eval_reports_for_stability(reports_dir)
    return summarize_stability(reports, requested_k=k, source_dir=reports_dir)


def render_stability(report: StabilityReport) -> str:
    lines = [
        "# Graph Eval Stability",
        "",
        f"- Source: `{report.source_dir}`",
        f"- Complete cases: `{report.complete_case_count}/{report.case_count}`",
        f"- Repeats per complete case: `{report.requested_k}`",
        f"- Single-run pass rate: `{report.single_pass_rate:.4f}`",
        f"- pass@{report.requested_k}: `{report.pass_at_k:.4f}`",
        f"- pass^{report.requested_k}: `{report.pass_hat_k:.4f}`",
        f"- consistency rate: `{report.consistency_rate:.4f}`",
        f"- unstable cases: `{report.unstable_case_count}`",
        f"- mean case duration: `{report.mean_duration:.4f}s` (stdev `{report.duration_stdev:.4f}`)",
        f"- mean case tokens: `{report.mean_tokens:.2f}` (stdev `{report.token_stdev:.2f}`)",
        f"- mean tool errors: `{report.mean_tool_errors:.4f}`",
        "",
        "## Cases",
        "",
        "| Case | Repeats | Passed | pass^k | Consistency | Mean Tokens | Token Stdev |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for item in report.cases:
        lines.append(
            f"| `{item['case_id']}` | {item['repeats']} | "
            f"{item['passed_repeats']}/{item['repeats']} | "
            f"{'PASS' if item['all_pass'] else 'FAIL'} | "
            f"{item['consistency']:.4f} | {item['mean_tokens']} | "
            f"{item['token_stdev']:.2f} |"
        )
    return "\n".join(lines) + "\n"


def save_stability_report(report: StabilityReport, root: Path) -> tuple[Path, Path]:
    root.mkdir(parents=True, exist_ok=True)
    stem = f"stability-{report.report_id}"
    json_path = root / f"{stem}.json"
    md_path = root / f"{stem}.md"
    json_path.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    md_path.write_text(render_stability(report), encoding="utf-8")
    return json_path, md_path
