from pathlib import Path

from evo_harness.graph_eval_summary import (
    load_graph_eval_reports,
    render_graph_eval_summary,
    save_graph_eval_summary,
    summarize_graph_eval_reports,
)


def make_report(eval_id: str, case_id: str, passed: bool):
    check = {
        "name": "material_read",
        "passed": passed,
        "details": "ok" if passed else "not read",
    }
    return {
        "eval_id": eval_id,
        "run_id": f"run-{eval_id}",
        "graph_id": "edu.explain-concept.graph",
        "case_id": case_id,
        "passed": passed,
        "passed_checks": 1 if passed else 0,
        "total_checks": 1,
        "duration_seconds": 1.0,
        "graph_duration_seconds": 2.0,
        "verifications": [check],
    }


def test_summary_aggregates_reports_and_rank_weak_verifiers():
    reports = [
        make_report("e1", "case-1", True),
        make_report("e2", "case-2", False),
    ]
    summary = summarize_graph_eval_reports(
        reports,
        graph_id="edu.explain-concept.graph",
        reports_dir=Path("/tmp/reports"),
    )

    assert summary.report_count == 2
    assert summary.passed_count == 1
    assert summary.failed_count == 1
    assert summary.pass_rate == 0.5
    assert summary.check_pass_rate == 0.5
    assert summary.verifier_stats["material_read"]["failed"] == 1
    assert summary.failures[0]["case_id"] == "case-2"
    assert "material_read" in render_graph_eval_summary(summary)


def test_summary_aggregates_model_usage_and_guard_counters():
    reports = [
        {
            **make_report("e1", "case-1", True),
            "total_usage": {
                "prompt_tokens": 10,
                "completion_tokens": 20,
                "total_tokens": 30,
                "model_request_count": 1,
            },
            "node_models": {"planner": "strong"},
            "node_usage": {
                "planner": {
                    "prompt_tokens": 10,
                    "completion_tokens": 20,
                    "total_tokens": 30,
                    "model_request_count": 1,
                }
            },
            "untrusted_marked_count": 1,
            "untrusted_flagged_count": 0,
            "approvals_required_count": 2,
        },
        {
            **make_report("e2", "case-2", True),
            "total_usage": {
                "prompt_tokens": 5,
                "completion_tokens": 10,
                "total_tokens": 15,
                "model_request_count": 1,
            },
            "node_models": {"planner": "strong"},
            "node_usage": {
                "planner": {
                    "prompt_tokens": 5,
                    "completion_tokens": 10,
                    "total_tokens": 15,
                    "model_request_count": 1,
                }
            },
            "untrusted_marked_count": 2,
            "untrusted_flagged_count": 1,
            "approvals_required_count": 0,
        },
    ]
    summary = summarize_graph_eval_reports(reports)

    assert summary.total_usage["total_tokens"] == 45
    assert summary.model_usage["strong"]["total_tokens"] == 45
    assert summary.model_usage["strong"]["node_runs"] == 2
    assert summary.untrusted_marked_count == 3
    assert summary.untrusted_flagged_count == 1
    assert summary.approvals_required_count == 2
    rendered = render_graph_eval_summary(summary)
    assert "Model Usage" in rendered
    assert "`strong`" in rendered


def test_load_reports_filters_by_graph_and_save_summary(tmp_path: Path):
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()
    for index, report in enumerate(
        [
            make_report("e1", "case-1", True),
            {
                **make_report("e2", "case-2", True),
                "graph_id": "other.graph",
            },
        ]
    ):
        path = reports_dir / f"{index}.json"
        import json

        path.write_text(json.dumps(report), encoding="utf-8")

    loaded = load_graph_eval_reports(
        reports_dir,
        graph_id="edu.explain-concept.graph",
    )
    assert len(loaded) == 1

    summary = summarize_graph_eval_reports(loaded)
    json_path, md_path = save_graph_eval_summary(summary, tmp_path / "summaries")
    assert json_path.exists()
    assert md_path.exists()
