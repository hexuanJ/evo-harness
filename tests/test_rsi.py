import asyncio
import json
from dataclasses import asdict
from pathlib import Path

import pytest

from evo_harness.graph_eval import GraphEvalCase, GraphEvalReport
from evo_harness.rsi import (
    RSIProposalError,
    RSIProposalStore,
    RSIRunner,
    apply_candidate_patch,
    propose_focus_term_patch,
    propose_patches,
    render_rsi_report,
)


def make_baseline(case_id: str = "case-1", *, missing_terms=None) -> GraphEvalReport:
    missing = missing_terms or ["约分"]
    verifications = [
        {
            "name": "grounded_terms",
            "passed": False,
            "details": (
                f"not_in_material=[]; not_in_output={missing!r}"
            ),
        },
        {"name": "required_terms", "passed": True, "details": "ok"},
    ]
    return GraphEvalReport(
        eval_id="eval-1",
        run_id="run-1",
        graph_id="edu.explain-concept.graph",
        case_id=case_id,
        status="failed",
        passed=False,
        passed_checks=0,
        total_checks=1,
        duration_seconds=1.0,
        graph_duration_seconds=1.0,
        inputs={"focus_terms": ["分子"]},
        executed_nodes=["node"],
        final_output={},
        verifications=verifications,
        total_usage={"total_tokens": 1000},
    )


def make_case(case_id: str = "case-1") -> GraphEvalCase:
    return GraphEvalCase(
        case_id=case_id,
        graph_id="edu.explain-concept.graph",
        inputs={"focus_terms": ["分子"]},
        grounded_terms=["约分"],
    )


def test_propose_focus_term_patch_extracts_missing_terms():
    proposal = propose_focus_term_patch(make_baseline())
    assert proposal is not None
    assert proposal.operation == "merge_focus_terms"
    assert proposal.patch["focus_terms"] == ["分子", "约分"]
    assert proposal.failure_names == ["grounded_terms"]


def test_apply_candidate_patch_is_narrow_and_validated():
    case = make_case()
    proposal = propose_focus_term_patch(make_baseline())
    assert proposal is not None
    patched = apply_candidate_patch(case, proposal)
    assert patched.inputs["focus_terms"] == ["分子", "约分"]
    assert case.inputs["focus_terms"] == ["分子"]

    proposal.operation = "replace_case"
    with pytest.raises(ValueError, match="unsupported"):
        apply_candidate_patch(case, proposal)


def test_proposals_append_and_load(tmp_path: Path):
    store = RSIProposalStore(tmp_path / "store")
    proposals = propose_patches([make_baseline("case-1"), make_baseline("case-2")])
    store.append_proposals(proposals)
    loaded = store.proposals()
    assert len(loaded) == 2
    assert {item["case_id"] for item in loaded} == {"case-1", "case-2"}


def test_approval_requires_candidate_report_and_explicit_confirm(tmp_path: Path):
    store = RSIProposalStore(tmp_path / "store")
    proposal = propose_focus_term_patch(make_baseline())
    assert proposal is not None
    proposal.status = "rejected_some_reason"
    proposal.decision = proposal.status
    proposal.candidate_report_path = str(tmp_path / "report.json")
    proposal.candidate_report_sha256 = "not-real"
    (tmp_path / "report.json").write_text("{}", encoding="utf-8")
    store.append_proposals([proposal])

    with pytest.raises(ValueError, match="not promotionable"):
        store.approve(
            proposal.proposal_id,
            approver="alice",
            reason="ok",
            confirm=True,
        )

    proposal.status = "candidate_for_promotion_after_human_review"
    proposal.decision = proposal.status
    proposal.candidate_report_sha256 = None
    store.append_proposals([proposal])
    with pytest.raises(ValueError, match="explicit confirm"):
        store.approve(
            proposal.proposal_id,
            approver="alice",
            reason="ok",
        )


class FakeGraphEvalRunner:
    def __init__(self, reports_dir: Path):
        self.reports_dir = reports_dir

    async def run_case(self, case: GraphEvalCase, workspace: Path, inputs_override=None):
        inputs = {**case.inputs, **(inputs_override or {})}
        passed = "约分" in inputs.get("focus_terms", [])
        report = GraphEvalReport(
            eval_id=f"candidate-{case.case_id}",
            run_id=f"candidate-{case.case_id}",
            graph_id=case.graph_id,
            case_id=case.case_id,
            status="passed" if passed else "failed",
            passed=passed,
            passed_checks=1 if passed else 0,
            total_checks=1,
            duration_seconds=0.8,
            graph_duration_seconds=0.8,
            inputs=inputs,
            executed_nodes=["node"],
            final_output={},
            verifications=[
                {
                    "name": "grounded_terms",
                    "passed": passed,
                    "details": "ok" if passed else "missing 约分",
                }
            ],
            total_usage={"total_tokens": 800},
        )
        return report


def test_rsi_runner_evaluates_and_promotes_candidate(tmp_path: Path):
    source = tmp_path / "workspace"
    source.mkdir()
    baseline = make_baseline()
    case = make_case()
    store = RSIProposalStore(tmp_path / "store")
    runner = RSIRunner(
        baseline_reports=[baseline],
        eval_cases=[case],
        graph_eval_runner=FakeGraphEvalRunner(tmp_path / "reports"),
        source_workspace=source,
        experiment_root=tmp_path / "experiments",
        proposal_store=store,
    )
    report = asyncio.run(runner.run())

    assert report.proposal_count == 1
    comparison = report.comparisons[0]
    assert comparison.winner == "candidate"
    assert comparison.decision == "candidate_for_promotion_after_human_review"
    assert comparison.candidate["total_tokens"] == 800
    assert Path(comparison.candidate_report_path).exists()
    assert store.proposals()[-1]["status"] == comparison.decision
    assert "RSI Candidate Report" in render_rsi_report(report)

    latest = store.latest_proposal(comparison.proposal.proposal_id)
    assert latest is not None
    _, approval = store.approve(
        comparison.proposal.proposal_id,
        approver="alice",
        reason="candidate fixes missing grounded term",
        confirm=True,
    )
    assert approval.action == "approve"
    assert store.approvals()[-1]["patch_sha256"]
    active = store.active_patch(
        graph_id=case.graph_id,
        case_id=case.case_id,
    )
    assert active is not None
    assert active["patch"]["focus_terms"] == ["分子", "约分"]
    patched_case = store.apply_active_patch(case)
    assert patched_case.inputs["focus_terms"] == ["分子", "约分"]
