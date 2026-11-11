"""Reproducible A/B experiments for model-routing configurations."""

from __future__ import annotations

import json
import shutil
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from .graph_eval import GraphEvalCase, GraphEvalRunner, GraphEvalReport
from .graph_eval_summary import GraphEvalSummary, summarize_graph_eval_reports


EXCLUDED_CLONE_ENTRIES = {"output", ".evo", "__pycache__", ".pytest_cache"}


@dataclass(frozen=True)
class RoutingVariant:
    """One arm of an explicit routing experiment."""

    name: str
    model_routing: Path | str | None = None
    cost_config: Path | str | None = None
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "model_routing": str(self.model_routing) if self.model_routing else None,
            "cost_config": str(self.cost_config) if self.cost_config else None,
            "description": self.description,
        }


@dataclass
class PairedCaseComparison:
    case_id: str
    passed: bool
    winner: str | None
    winner_basis: str
    variants: dict[str, dict[str, Any]]


@dataclass
class RoutingExperimentReport:
    experiment_id: str
    graph_id: str
    case_count: int
    variants: list[RoutingVariant]
    summaries: dict[str, GraphEvalSummary]
    case_comparisons: list[PairedCaseComparison]
    recommended_variant: str | None
    recommendation_basis: str
    decision: str
    source_workspace: str
    experiment_root: str
    created_at: float

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["summaries"] = {
            name: summary.to_dict() for name, summary in self.summaries.items()
        }
        return value


def _usage_total(report: GraphEvalReport | dict[str, Any]) -> int:
    if isinstance(report, GraphEvalReport):
        return int(report.total_usage.get("total_tokens", 0))
    return int(report.get("total_usage", {}).get("total_tokens", 0))


def _duration_total(report: GraphEvalReport | dict[str, Any]) -> float:
    if isinstance(report, GraphEvalReport):
        return float(report.graph_duration_seconds or report.duration_seconds)
    value = report.get("graph_duration_seconds")
    if value is None:
        value = report.get("duration_seconds", 0)
    return float(value)


def _variant_report_digest(report: GraphEvalReport) -> dict[str, Any]:
    return {
        "eval_id": report.eval_id,
        "run_id": report.run_id,
        "status": report.status,
        "passed": report.passed,
        "passed_checks": report.passed_checks,
        "total_checks": report.total_checks,
        "duration_seconds": report.duration_seconds,
        "graph_duration_seconds": report.graph_duration_seconds,
        "total_usage": dict(report.total_usage),
        "total_cost": dict(report.total_cost),
        "node_models": dict(report.node_models),
        "node_usage": {
            node: dict(usage) for node, usage in report.node_usage.items()
        },
        "node_cost": {
            node: dict(cost) for node, cost in report.node_cost.items()
        },
        "untrusted_marked_count": report.untrusted_marked_count,
        "untrusted_flagged_count": report.untrusted_flagged_count,
        "approvals_required_count": report.approvals_required_count,
        "error": report.error,
    }


def compare_case_reports(
    case_id: str,
    reports: dict[str, GraphEvalReport],
) -> PairedCaseComparison:
    """Pair two or more reports using quality first, then efficiency."""

    if not reports:
        raise ValueError("at least one report is required")
    if len(set(reports)) != len(reports):
        raise ValueError("variant names must be unique")

    passed_count = sum(report.passed for report in reports.values())
    passed = passed_count == len(reports)
    winner: str | None = None
    basis = "tie"

    only_passed = [name for name, report in reports.items() if report.passed]
    if len(only_passed) == 1:
        winner = only_passed[0]
        basis = "only_passing_variant"
    elif len(only_passed) > 1:
        max_checks = max(
            reports[name].passed_checks
            for name in only_passed
        )
        finalists = [
            name for name in only_passed
            if reports[name].passed_checks == max_checks
        ]
        if len(finalists) > 1:
            min_tokens = min(_usage_total(reports[name]) for name in finalists)
            finalists = [
                name for name in finalists
                if _usage_total(reports[name]) == min_tokens
            ]
            if len(finalists) == 1:
                winner = finalists[0]
                basis = "equal_quality_fewer_total_tokens"
        elif len(finalists) == 1:
            winner = finalists[0]
            basis = "more_passing_checks"

    if winner is None and len(only_passed) == 0:
        basis = "all_variants_failed"
    elif winner is not None and passed:
        basis = basis if basis != "tie" else "all_variants_equal"

    return PairedCaseComparison(
        case_id=case_id,
        passed=passed,
        winner=winner,
        winner_basis=basis,
        variants={
            name: _variant_report_digest(report)
            for name, report in reports.items()
        },
    )


def choose_experiment_winner(
    summaries: dict[str, GraphEvalSummary],
    comparisons: list[PairedCaseComparison],
    *,
    baseline_name: str | None = None,
) -> tuple[str | None, str, str]:
    """Return variant, basis and a conservative two-dimensional decision."""

    if not summaries:
        return None, "no_reports", "do_not_promote"

    best_pass_rate = max(summary.pass_rate for summary in summaries.values())
    finalists = [
        name for name, summary in summaries.items()
        if summary.pass_rate == best_pass_rate
    ]
    if len(finalists) == 1:
        winner = finalists[0]
        basis = "higher_case_pass_rate"
    else:
        best_check_rate = max(
            summaries[name].check_pass_rate for name in finalists
        )
        finalists = [
            name for name in finalists
            if summaries[name].check_pass_rate == best_check_rate
        ]
        if len(finalists) == 1:
            winner = finalists[0]
            basis = "higher_check_pass_rate"
        else:
            winner = None
            basis = "tie"
            known_cost_names = [
                name for name in finalists
                if summaries[name].total_cost.get("pricing_known") is True
            ]
            if (
                len(known_cost_names) == len(finalists)
                and len({
                    summaries[name].total_cost.get("currency", "USD")
                    for name in finalists
                }) == 1
            ):
                min_cost = min(
                    float(summaries[name].total_cost.get("amount", 0))
                    for name in finalists
                )
                finalists = [
                    name for name in finalists
                    if float(summaries[name].total_cost.get("amount", 0))
                    == min_cost
                ]
                if len(finalists) == 1:
                    winner = finalists[0]
                    basis = "equal_quality_lower_estimated_cost"

            if winner is None and len(finalists) > 1:
                min_tokens = min(
                    int(summaries[name].total_usage.get("total_tokens", 0))
                    for name in finalists
                )
                finalists = [
                    name for name in finalists
                    if int(summaries[name].total_usage.get("total_tokens", 0))
                    == min_tokens
                ]
                if len(finalists) == 1:
                    winner = finalists[0]
                    basis = "equal_quality_fewer_total_tokens"

            if winner is None:
                winner = sorted(finalists)[0]
                basis = "tie"

    baseline = baseline_name or next(iter(summaries))
    if baseline not in summaries:
        return winner, basis, "do_not_promote"

    baseline_cases = {
        comparison.case_id
        for comparison in comparisons
        if comparison.variants.get(baseline, {}).get("passed") is True
    }
    candidate_cases_by_name = {
        name: {
            comparison.case_id
            for comparison in comparisons
            if comparison.variants.get(name, {}).get("passed") is True
        }
        for name in summaries
        if name != baseline
    }
    quality_up = sorted(
        set.union(*candidate_cases_by_name.values()) - baseline_cases
        if candidate_cases_by_name else set()
    )
    candidates_with_regression = [
        name
        for name, candidate_cases in candidate_cases_by_name.items()
        if baseline_cases - candidate_cases
    ]

    efficiency_up = basis in {
        "equal_quality_fewer_total_tokens",
        "equal_quality_lower_estimated_cost",
    }
    candidate = winner if winner != baseline else None

    if not candidate_cases_by_name or (not quality_up and not efficiency_up):
        decision = "tie_no_promotion"
    elif candidates_with_regression:
        decision = "do_not_promote_quality_regressions_present"
    elif quality_up or (efficiency_up and candidate is not None):
        decision = "candidate_for_promotion_after_human_review"
    else:
        decision = "tie_no_promotion"

    if candidates_with_regression:
        return winner, basis, "do_not_promote_quality_regressions_present"
    if quality_up or (efficiency_up and candidate is not None):
        return winner, basis, "candidate_for_promotion_after_human_review"
    return winner, basis, decision


def clone_eval_workspace(source: Path, target: Path) -> Path:
    """Clone inputs without copying stale outputs, traces or caches."""

    source = Path(source)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError(f"experiment workspace already exists: {target}")
    if not source.exists():
        raise FileNotFoundError(f"source workspace does not exist: {source}")

    shutil.copytree(
        source,
        target,
        ignore=shutil.ignore_patterns(
            *(f"{item}" for item in EXCLUDED_CLONE_ENTRIES)
        ),
    )
    (target / "output").mkdir(parents=True, exist_ok=True)
    return target


RunnerBuilder = Callable[[Path, RoutingVariant, Path], GraphEvalRunner]


class RoutingExperiment:
    """Run the same eval cases for each routing arm and compare them pairwise."""

    def __init__(
        self,
        graph_id: str,
        variants: list[RoutingVariant],
        eval_cases: list[GraphEvalCase],
        graph_provider: Callable[[str], Any],
        graph_runner_builder: RunnerBuilder,
        source_workspace: Path,
        experiment_root: Path,
    ):
        names = [variant.name for variant in variants]
        if len(variants) < 2:
            raise ValueError("routing experiment needs at least two variants")
        if len(set(names)) != len(names):
            raise ValueError("routing variant names must be unique")
        if any(not variant.name for variant in variants):
            raise ValueError("routing variant names cannot be empty")
        if not eval_cases:
            raise ValueError("routing experiment needs at least one eval case")
        self.graph_id = graph_id
        self.variants = variants
        self.eval_cases = eval_cases
        self.graph_provider = graph_provider
        self.graph_runner_builder = graph_runner_builder
        self.source_workspace = Path(source_workspace)
        self.experiment_root = Path(experiment_root)

    def _safe_name(self, value: str) -> str:
        return "".join(
            ch if ch.isalnum() or ch in "-_" else "-"
            for ch in value.lower()
        ).strip("-") or "variant"

    async def run(self, limit: int | None = None) -> RoutingExperimentReport:
        experiment_id = uuid.uuid4().hex
        cases = self.eval_cases[:limit] if limit is not None else self.eval_cases
        cases = [case for case in cases if case.graph_id == self.graph_id]
        if not cases:
            raise ValueError(f"no eval cases found for graph: {self.graph_id}")

        root = self.experiment_root / experiment_id
        reports: dict[str, list[GraphEvalReport]] = {}

        for variant in self.variants:
            safe_variant = self._safe_name(variant.name)
            variant_reports: list[GraphEvalReport] = []
            reports_dir = root / "variants" / safe_variant / "reports"

            for case in cases:
                case_workspace = (
                    root
                    / "variants"
                    / safe_variant
                    / "workspaces"
                    / self._safe_name(case.case_id)
                )
                clone_eval_workspace(self.source_workspace, case_workspace)
                runner = self.graph_runner_builder(
                    case_workspace,
                    variant,
                    reports_dir,
                )
                report = await runner.run_case(case, case_workspace)
                variant_reports.append(report)

            reports[variant.name] = variant_reports

        summaries = {
            variant.name: summarize_graph_eval_reports(
                [report.to_dict() for report in reports[variant.name]],
                graph_id=self.graph_id,
                reports_dir=root / "variants" / self._safe_name(variant.name) / "reports",
            )
            for variant in self.variants
        }

        reports_by_case: dict[str, dict[str, GraphEvalReport]] = {}
        for variant_name, variant_reports in reports.items():
            for report in variant_reports:
                reports_by_case.setdefault(report.case_id, {})[variant_name] = report
        comparisons = [
            compare_case_reports(case_id, variant_reports)
            for case_id, variant_reports in sorted(reports_by_case.items())
        ]
        winner, basis, decision = choose_experiment_winner(
            summaries,
            comparisons,
            baseline_name=self.variants[0].name,
        )

        return RoutingExperimentReport(
            experiment_id=experiment_id,
            graph_id=self.graph_id,
            case_count=len(cases),
            variants=list(self.variants),
            summaries=summaries,
            case_comparisons=comparisons,
            recommended_variant=winner,
            recommendation_basis=basis,
            decision=decision,
            source_workspace=str(self.source_workspace),
            experiment_root=str(root),
            created_at=time.time(),
        )


def render_routing_experiment(report: RoutingExperimentReport) -> str:
    lines = [
        "# Routing Experiment",
        "",
        f"- Experiment: `{report.experiment_id}`",
        f"- Graph: `{report.graph_id}`",
        f"- Cases: `{report.case_count}`",
        f"- Recommendation: `{report.recommended_variant or '<none>'}`",
        f"- Basis: `{report.recommendation_basis}`",
        f"- Decision: `{report.decision}`",
        "",
        "## Variant Summary",
        "",
        "| Variant | Cases | Passed | Failed | Pass Rate | Checks | Tokens | Avg Duration |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for variant in report.variants:
        summary = report.summaries[variant.name]
        lines.append(
            f"| `{variant.name}` | {summary.report_count} | "
            f"{summary.passed_count} | {summary.failed_count} | "
            f"{summary.pass_rate:.4f} | "
            f"{summary.passed_checks}/{summary.total_checks} | "
            f"{int(summary.total_usage.get('total_tokens', 0))} | "
            f"{summary.average_duration_seconds:.6f}s |"
        )

    lines.extend(
        [
            "",
            "## Model Usage",
            "",
        ]
    )
    for variant in report.variants:
        lines.append(f"### `{variant.name}`")
        lines.extend(["", "| Model | Requests | Prompt | Completion | Total |", "|---|---:|---:|---:|---:|"])
        usage = report.summaries[variant.name].model_usage
        if not usage:
            lines.append("| _none_ | 0 | 0 | 0 | 0 |")
        for model in sorted(usage):
            item = usage[model]
            lines.append(
                f"| `{model}` | {item['model_request_count']} | "
                f"{item['prompt_tokens']} | {item['completion_tokens']} | "
                f"{item['total_tokens']} |"
            )
        lines.append("")

    lines.extend(
        [
            "## Case Comparison",
            "",
            "| Case | All Passed | Winner | Basis |",
            "|---|---|---|---|",
        ]
    )
    for comparison in report.case_comparisons:
        winner = comparison.winner or "`<none>`"
        lines.append(
            f"| `{comparison.case_id}` | {comparison.passed} | "
            f"{winner} | `{comparison.winner_basis}` |"
        )

    lines.extend(
        [
            "",
            "## Decision Notes",
            "",
            "- Quality is ranked before token/cost efficiency.",
            "- A variant with any case-level quality regression is not promoted.",
            "- Unknown prices are reported as `pricing_known=false`; token savings "
              "are not relabeled as cost savings.",
            "- Human approval is still required before changing active routing.",
        ]
    )
    return "\n".join(lines) + "\n"


def save_routing_experiment(
    report: RoutingExperimentReport,
    root: Path,
) -> tuple[Path, Path]:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    json_path = root / f"{report.experiment_id}.json"
    md_path = root / f"{report.experiment_id}.md"
    json_path.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    md_path.write_text(render_routing_experiment(report), encoding="utf-8")
    return json_path, md_path
