from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .costs import CostCalculator


@dataclass
class GraphEvalSummary:
    summary_id: str
    graph_id: str | None
    report_count: int
    passed_count: int
    failed_count: int
    pass_rate: float
    total_checks: int
    passed_checks: int
    check_pass_rate: float
    total_duration_seconds: float
    average_duration_seconds: float
    average_graph_duration_seconds: float | None
    verifier_stats: dict[str, dict[str, Any]]
    failures: list[dict[str, Any]]
    cases: list[dict[str, Any]]
    generated_at: float = field(default_factory=time.time)
    reports_dir: str | None = None
    total_usage: dict[str, int] = field(default_factory=dict)
    total_cost: dict[str, Any] = field(default_factory=dict)
    model_usage: dict[str, dict[str, int]] = field(default_factory=dict)
    untrusted_marked_count: int = 0
    untrusted_flagged_count: int = 0
    approvals_required_count: int = 0
    argument_accuracy: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_graph_eval_reports(
    reports_dir: Path,
    graph_id: str | None = None,
) -> list[dict[str, Any]]:
    root = Path(reports_dir)
    if not root.exists():
        return []

    reports: list[dict[str, Any]] = []
    for path in sorted(root.glob("*.json")):
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(report, dict) or "eval_id" not in report:
            continue
        if graph_id and report.get("graph_id") != graph_id:
            continue
        reports.append(report)
    return reports


def _rate(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def summarize_graph_eval_reports(
    reports: list[dict[str, Any]],
    graph_id: str | None = None,
    reports_dir: Path | None = None,
) -> GraphEvalSummary:
    passed_count = sum(1 for report in reports if report.get("passed") is True)
    total_checks = sum(int(report.get("total_checks", 0)) for report in reports)
    passed_checks = sum(int(report.get("passed_checks", 0)) for report in reports)
    durations = [float(report.get("duration_seconds", 0)) for report in reports]
    graph_durations = [
        float(report.get("graph_duration_seconds"))
        for report in reports
        if report.get("graph_duration_seconds") is not None
    ]

    verifier_stats: dict[str, dict[str, Any]] = {}
    failures: list[dict[str, Any]] = []
    cases: list[dict[str, Any]] = []
    total_usage: dict[str, int] = {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "model_request_count": 0,
    }
    total_cost: dict[str, Any] = {}
    model_usage: dict[str, dict[str, int]] = {}
    untrusted_marked_count = 0
    untrusted_flagged_count = 0
    approvals_required_count = 0
    argument_accuracies: list[float] = []

    for report in reports:
        case_id = str(report.get("case_id", "unknown"))
        passed = report.get("passed") is True
        cases.append(
            {
                "eval_id": report.get("eval_id"),
                "run_id": report.get("run_id"),
                "case_id": case_id,
                "passed": passed,
                "passed_checks": report.get("passed_checks", 0),
                "total_checks": report.get("total_checks", 0),
                "duration_seconds": report.get("duration_seconds"),
            }
        )

        for verification in report.get("verifications", []):
            name = str(verification.get("name", "unknown"))
            passed_check = verification.get("passed") is True
            stat = verifier_stats.setdefault(
                name,
                {"passed": 0, "failed": 0, "total": 0, "pass_rate": 0.0},
            )
            stat["total"] += 1
            if passed_check:
                stat["passed"] += 1
            else:
                stat["failed"] += 1
                failures.append(
                    {
                        "graph_id": report.get("graph_id"),
                        "case_id": case_id,
                        "eval_id": report.get("eval_id"),
                        "verifier": name,
                        "details": verification.get("details", ""),
                    }
                )

        usage = report.get("total_usage")
        if isinstance(usage, dict):
            for key in total_usage:
                total_usage[key] += int(usage.get(key, 0))

        cost = report.get("total_cost")
        if isinstance(cost, dict) and cost:
            if not total_cost:
                total_cost = dict(cost)
            else:
                try:
                    total_cost = CostCalculator.add_costs(total_cost, cost)
                except ValueError as exc:
                    # Do not hide a configuration error when aggregating costs.
                    raise ValueError(
                        f"cannot aggregate graph eval costs for "
                        f"{report.get('eval_id')}: {exc}"
                    ) from exc

        node_models = report.get("node_models")
        node_usage = report.get("node_usage")
        if isinstance(node_models, dict) and isinstance(node_usage, dict):
            for node, model in node_models.items():
                usage = node_usage.get(node)
                if not isinstance(usage, dict):
                    continue
                stat = model_usage.setdefault(
                    str(model),
                    {
                        "prompt_tokens": 0,
                        "completion_tokens": 0,
                        "total_tokens": 0,
                        "model_request_count": 0,
                        "node_runs": 0,
                    },
                )
                for key in (
                    "prompt_tokens",
                    "completion_tokens",
                    "total_tokens",
                    "model_request_count",
                ):
                    stat[key] += int(usage.get(key, 0))
                stat["node_runs"] += 1

        untrusted_marked_count += int(
            report.get("untrusted_marked_count", 0)
        )
        untrusted_flagged_count += int(
            report.get("untrusted_flagged_count", 0)
        )
        approvals_required_count += int(
            report.get("approvals_required_count", 0)
        )
        if report.get("argument_accuracy") is not None:
            argument_accuracies.append(float(report["argument_accuracy"]))

    for stat in verifier_stats.values():
        stat["pass_rate"] = _rate(int(stat["passed"]), int(stat["total"]))

    return GraphEvalSummary(
        summary_id=uuid.uuid4().hex,
        graph_id=graph_id,
        report_count=len(reports),
        passed_count=passed_count,
        failed_count=len(reports) - passed_count,
        pass_rate=_rate(passed_count, len(reports)),
        total_checks=total_checks,
        passed_checks=passed_checks,
        check_pass_rate=_rate(passed_checks, total_checks),
        total_duration_seconds=round(sum(durations), 6),
        average_duration_seconds=round(sum(durations) / len(durations), 6)
        if durations
        else 0.0,
        average_graph_duration_seconds=round(
            sum(graph_durations) / len(graph_durations), 6
        )
        if graph_durations
        else None,
        verifier_stats=verifier_stats,
        failures=failures,
        cases=cases,
        reports_dir=str(reports_dir) if reports_dir else None,
        total_usage=total_usage,
        total_cost=total_cost,
        model_usage=model_usage,
        untrusted_marked_count=untrusted_marked_count,
        untrusted_flagged_count=untrusted_flagged_count,
        approvals_required_count=approvals_required_count,
        argument_accuracy=round(
            sum(argument_accuracies) / len(argument_accuracies), 6
        )
        if argument_accuracies
        else None,
    )


def render_graph_eval_summary(summary: GraphEvalSummary) -> str:
    lines = [
        "# Graph Eval Summary",
        "",
        f"- Summary ID: `{summary.summary_id}`",
        f"- Graph: `{summary.graph_id or '<all>'}`",
        f"- Reports: `{summary.report_count}`",
        f"- Passed: `{summary.passed_count}`",
        f"- Failed: `{summary.failed_count}`",
        f"- Case pass rate: `{summary.pass_rate:.4f}`",
        f"- Check pass rate: `{summary.passed_checks}/{summary.total_checks} "
        f"({summary.check_pass_rate:.4f})`",
        f"- Average duration: `{summary.average_duration_seconds:.6f}s`",
    ]
    if summary.average_graph_duration_seconds is not None:
        lines.append(
            f"- Average graph duration: `{summary.average_graph_duration_seconds:.6f}s`"
        )
    if summary.total_usage:
        lines.append(f"- Total tokens: `{summary.total_usage['total_tokens']}`")
    if summary.total_cost:
        cost = summary.total_cost
        lines.append(
            f"- Estimated cost: `{cost.get('amount', 0)} "
            f"{cost.get('currency', 'USD')}` "
            f"(pricing_known={str(cost.get('pricing_known', False)).lower()})"
        )
    lines.append(
        f"- Untrusted outputs marked: `{summary.untrusted_marked_count}`"
    )
    lines.append(f"- Injection flags: `{summary.untrusted_flagged_count}`")
    lines.append(f"- Approval decisions: `{summary.approvals_required_count}`")

    if summary.model_usage:
        lines.extend(
            [
                "",
                "## Model Usage",
                "",
                "| Model | Requests | Prompt | Completion | Total | Node Runs |",
                "|---|---:|---:|---:|---:|---:|",
            ]
        )
        for model in sorted(summary.model_usage):
            usage = summary.model_usage[model]
            lines.append(
                f"| `{model}` | {usage['model_request_count']} | "
                f"{usage['prompt_tokens']} | {usage['completion_tokens']} | "
                f"{usage['total_tokens']} | {usage['node_runs']} |"
            )

    lines.extend(
        [
            "",
            "## Verifier Performance",
            "",
            "| Verifier | Passed | Failed | Total | Pass Rate |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for name in sorted(summary.verifier_stats):
        stat = summary.verifier_stats[name]
        lines.append(
            f"| `{name}` | {stat['passed']} | {stat['failed']} | "
            f"{stat['total']} | {stat['pass_rate']:.4f} |"
        )

    if summary.failures:
        lines.extend(
            [
                "",
                "## Failures",
                "",
                "| Case | Verifier | Details |",
                "|---|---|---|",
            ]
        )
        for failure in summary.failures:
            details = str(failure.get("details", "")).replace("|", "\\|").replace("\n", " ")
            lines.append(
                f"| `{failure.get('case_id')}` | `{failure.get('verifier')}` | {details} |"
            )

    lines.extend(
        [
            "",
            "## Cases",
            "",
            "| Case | Result | Checks | Duration |",
            "|---|---|---:|---:|",
        ]
    )
    for case in summary.cases:
        result = "PASS" if case.get("passed") else "FAIL"
        lines.append(
            f"| `{case.get('case_id')}` | {result} | "
            f"{case.get('passed_checks')}/{case.get('total_checks')} | "
            f"{case.get('duration_seconds', 0):.6f} |"
        )

    return "\n".join(lines) + "\n"


def save_graph_eval_summary(
    summary: GraphEvalSummary,
    root: Path,
) -> tuple[Path, Path]:
    root.mkdir(parents=True, exist_ok=True)
    json_path = root / f"{summary.summary_id}.json"
    md_path = root / f"{summary.summary_id}.md"
    json_path.write_text(
        json.dumps(summary.to_dict(), ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    md_path.write_text(render_graph_eval_summary(summary), encoding="utf-8")
    return json_path, md_path
