from evo_harness.edu_benchmark import (
    render_edu_benchmark,
    summarize_edu_benchmark,
)


def make_report(case_id: str, topic: str, *, passed: bool = True):
    return {
        "case_id": case_id,
        "graph_id": "edu.explain-concept.graph",
        "passed": passed,
        "passed_checks": 1 if passed else 0,
        "total_checks": 1,
        "duration_seconds": 2.0,
        "total_usage": {
            "prompt_tokens": 10,
            "completion_tokens": 5,
            "total_tokens": 15,
            "model_request_count": 1,
        },
        "node_models": {"planner": "flash"},
        "node_usage": {
            "planner": {
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "total_tokens": 15,
                "model_request_count": 1,
            }
        },
        "verifications": [
            {"name": "grounded_terms", "passed": passed, "details": "ok"}
        ],
        "tags": {"domain": "biology", "topic": topic},
    }


def test_summarize_groups_models_and_failures():
    reports = [
        make_report("case-1", "cells"),
        make_report("case-2", "cells", passed=False),
    ]
    summary = summarize_edu_benchmark(reports)

    assert summary.report_count == 2
    assert summary.passed_count == 1
    assert summary.total_checks == 2
    assert summary.total_tokens == 30
    assert summary.groups["topic"]["cells"]["cases"] == 2
    assert summary.verifier_failures["grounded_terms"] == 1
    assert summary.model_usage["flash"]["node_runs"] == 2
    assert "EduHarness-Bench Report" in render_edu_benchmark(summary)
