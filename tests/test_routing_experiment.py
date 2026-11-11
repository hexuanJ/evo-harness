import asyncio
import json
from pathlib import Path

import pytest

from evo_harness.graph_eval import GraphEvalCase, GraphEvalReport
from evo_harness.graph_eval_summary import summarize_graph_eval_reports
from evo_harness.routing_experiment import (
    PairedCaseComparison,
    RoutingExperiment,
    RoutingVariant,
    choose_experiment_winner,
    clone_eval_workspace,
    compare_case_reports,
    render_routing_experiment,
    save_routing_experiment,
)


def make_report(
    eval_id: str,
    case_id: str,
    *,
    passed: bool = True,
    passed_checks: int = 1,
    total_tokens: int = 100,
    duration: float = 1.0,
) -> GraphEvalReport:
    return GraphEvalReport(
        eval_id=eval_id,
        run_id=f"run-{eval_id}",
        graph_id="routing.graph",
        case_id=case_id,
        status="passed" if passed else "failed",
        passed=passed,
        passed_checks=passed_checks,
        total_checks=1,
        duration_seconds=duration,
        graph_duration_seconds=duration,
        inputs={},
        executed_nodes=["node"],
        final_output={},
        verifications=[],
        total_usage={
            "prompt_tokens": total_tokens - 1,
            "completion_tokens": 1,
            "total_tokens": total_tokens,
            "model_request_count": 1,
        },
        total_cost={"amount": 0, "currency": "USD", "pricing_known": False},
        node_models={"node": "model"},
        node_usage={
            "node": {
                "prompt_tokens": total_tokens - 1,
                "completion_tokens": 1,
                "total_tokens": total_tokens,
                "model_request_count": 1,
            }
        },
    )


def test_compare_case_prefers_only_passing_variant():
    reports = {
        "baseline": make_report("b1", "case-1", passed=False),
        "candidate": make_report("c1", "case-1", passed=True),
    }
    comparison = compare_case_reports("case-1", reports)
    assert comparison.winner == "candidate"
    assert comparison.winner_basis == "only_passing_variant"


def test_compare_case_prefers_equal_quality_fewer_tokens():
    reports = {
        "baseline": make_report("b1", "case-1", total_tokens=200),
        "candidate": make_report("c1", "case-1", total_tokens=120),
    }
    comparison = compare_case_reports("case-1", reports)
    assert comparison.winner == "candidate"
    assert comparison.winner_basis == "equal_quality_fewer_total_tokens"


def test_choose_winner_does_not_promote_quality_regression():
    summary_a = summarize_graph_eval_reports(
        [make_report("a1", "case-1", passed=False).to_dict()]
    )
    summary_b = summarize_graph_eval_reports(
        [make_report("b1", "case-1", passed=True).to_dict()]
    )
    comparison = compare_case_reports(
        "case-1",
        {"a": make_report("a1", "case-1", passed=False),
         "b": make_report("b1", "case-1", passed=True)},
    )
    winner, basis, decision = choose_experiment_winner(
        {"a": summary_a, "b": summary_b},
        [comparison],
    )
    assert winner == "b"
    assert basis == "higher_case_pass_rate"
    assert decision == "candidate_for_promotion_after_human_review"


def test_choose_winner_accepts_partial_quality_improvement_without_regression():
    baseline_reports = [
        make_report("b1", "case-1", passed=True),
        make_report("b2", "case-2", passed=True),
        make_report("b3", "case-3", passed=False),
    ]
    candidate_reports = [
        make_report("c1", "case-1", passed=True),
        make_report("c2", "case-2", passed=True),
        make_report("c3", "case-3", passed=True),
    ]
    summaries = {
        "baseline": summarize_graph_eval_reports(
            [item.to_dict() for item in baseline_reports]
        ),
        "candidate": summarize_graph_eval_reports(
            [item.to_dict() for item in candidate_reports]
        ),
    }
    comparisons = [
        compare_case_reports(
            f"case-{index}",
            {
                "baseline": baseline_reports[index - 1],
                "candidate": candidate_reports[index - 1],
            },
        )
        for index in range(1, 4)
    ]
    winner, basis, decision = choose_experiment_winner(
        summaries,
        comparisons,
        baseline_name="baseline",
    )
    assert winner == "candidate"
    assert basis == "higher_case_pass_rate"
    assert decision == "candidate_for_promotion_after_human_review"


def test_choose_winner_rejects_partial_improvement_with_new_regression():
    outcomes = {
        "baseline": [True, True, False],
        "candidate": [True, False, True],
    }
    reports = {
        name: [
            make_report(
                f"{name}-{index}", f"case-{index}", passed=passed
            )
            for index, passed in enumerate(outcomes[name], 1)
        ]
        for name in outcomes
    }
    summaries = {
        name: summarize_graph_eval_reports(
            [item.to_dict() for item in items]
        )
        for name, items in reports.items()
    }
    comparisons = [
        compare_case_reports(
            f"case-{index}",
            {name: reports[name][index - 1] for name in outcomes},
        )
        for index in range(1, 4)
    ]
    winner, basis, decision = choose_experiment_winner(
        summaries,
        comparisons,
        baseline_name="baseline",
    )
    assert winner == "baseline"
    assert basis == "tie"
    assert decision == "do_not_promote_quality_regressions_present"


def test_choose_winner_uses_known_cost_before_tokens():
    summaries = {
        name: summarize_graph_eval_reports(
            [make_report(f"{name}-1", "case-1", total_tokens=tokens).to_dict()]
        )
        for name, tokens in (("baseline", 500), ("token-saver", 100))
    }
    # Make the nominally more expensive-token arm cheaper after pricing.
    summaries["baseline"].total_cost = {
        "amount": 0.01,
        "currency": "CNY",
        "pricing_known": True,
    }
    summaries["token-saver"].total_cost = {
        "amount": 0.02,
        "currency": "CNY",
        "pricing_known": True,
    }
    winner, basis, decision = choose_experiment_winner(summaries, [])

    assert winner == "baseline"
    assert basis == "equal_quality_lower_estimated_cost"
    assert decision == "tie_no_promotion"


def test_clone_eval_workspace_excludes_stale_outputs(tmp_path: Path):
    source = tmp_path / "source"
    (source / "edu").mkdir(parents=True)
    (source / "edu" / "material.md").write_text("material", encoding="utf-8")
    (source / "output").mkdir()
    (source / "output" / "stale.md").write_text("stale", encoding="utf-8")
    target = clone_eval_workspace(source, tmp_path / "target")

    assert (target / "edu" / "material.md").exists()
    assert not (target / "output" / "stale.md").exists()
    assert (target / "output").is_dir()
    with pytest.raises(FileExistsError):
        clone_eval_workspace(source, target)


class FakeGraphEvalRunner:
    def __init__(self, suffix: str):
        self.suffix = suffix

    async def run_case(self, case: GraphEvalCase, workspace: Path) -> GraphEvalReport:
        report = make_report(
            f"{self.suffix}-{case.case_id}",
            case.case_id,
            total_tokens=100 if self.suffix == "baseline" else 80,
            duration=2.0 if self.suffix == "baseline" else 1.5,
        )
        return report


def test_routing_experiment_runs_and_saves_report(tmp_path: Path):
    source = tmp_path / "workspace"
    source.mkdir()
    (source / "material.md").write_text("material", encoding="utf-8")
    case = GraphEvalCase(
        case_id="case-1",
        graph_id="routing.graph",
        inputs={},
    )
    variants = [
        RoutingVariant(name="baseline"),
        RoutingVariant(name="candidate", model_routing="routing.json"),
    ]

    def builder(
        workspace: Path,
        variant: RoutingVariant,
        reports_dir: Path,
    ) -> FakeGraphEvalRunner:
        assert reports_dir.name == "reports"
        return FakeGraphEvalRunner(variant.name)

    experiment = RoutingExperiment(
        graph_id="routing.graph",
        variants=variants,
        eval_cases=[case],
        graph_provider=lambda graph_id: {"id": graph_id},
        graph_runner_builder=builder,
        source_workspace=source,
        experiment_root=tmp_path / "experiments",
    )
    report = asyncio.run(experiment.run())

    assert report.case_count == 1
    assert report.recommended_variant == "candidate"
    assert report.recommendation_basis == "equal_quality_fewer_total_tokens"
    assert report.decision == "candidate_for_promotion_after_human_review"
    assert report.case_comparisons[0].variants["candidate"]["total_usage"]["total_tokens"] == 80

    for variant in variants:
        suffix = variant.name
        experiment_dir = Path(report.experiment_root)
        assert (
            experiment_dir / "variants" / suffix / "workspaces" / "case-1" / "material.md"
        ).exists()

    json_path, md_path = save_routing_experiment(report, tmp_path / "reports")
    assert json_path.exists()
    assert md_path.exists()
    loaded = json.loads(json_path.read_text(encoding="utf-8"))
    assert loaded["recommended_variant"] == "candidate"
    assert "candidate_for_promotion_after_human_review" in md_path.read_text(encoding="utf-8")
