import json
from pathlib import Path

import pytest

from evo_harness.stability import analyze_stability, render_stability


def make_report(path: Path, case_id: str, run_id: str, passed: bool, tokens: int):
    return {
        "case_id": case_id,
        "run_id": run_id,
        "graph_id": "edu.rag-explain.graph",
        "passed": passed,
        "passed_checks": 11 if passed else 9,
        "total_checks": 11,
        "duration_seconds": 1.0 + (0 if passed else 0.5),
        "total_usage": {"total_tokens": tokens},
        "tool_errors": 0 if passed else 1,
    }


def test_stability_reports_pass_at_k_and_pass_hat_k(tmp_path: Path):
    reports = []
    for repeat in range(5):
        reports.append(
            make_report(tmp_path, "stable", f"stable-{repeat}", True, 1000 + repeat)
        )
    outcomes = [True, True, False, False, False]
    for repeat, passed in enumerate(outcomes):
        reports.append(
            make_report(tmp_path, "flaky", f"flaky-{repeat}", passed, 2000 + repeat)
        )
    root = tmp_path / "reports"
    root.mkdir()
    for index, report in enumerate(reports):
        (root / f"{index}.json").write_text(json.dumps(report), encoding="utf-8")

    result = analyze_stability(reports_dir=root, k=5)
    rendered = render_stability(result)

    assert result.complete_case_count == 2
    assert result.single_pass_rate == 0.7
    assert result.pass_at_k == 1.0
    assert result.pass_hat_k == 0.5
    assert result.consistency_rate == 0.8
    assert result.unstable_case_count == 1
    flaky = next(item for item in result.cases if item["case_id"] == "flaky")
    assert flaky["passed_repeats"] == 2
    assert flaky["unstable"] is True
    assert "pass^5: `0.5000`" in rendered


def test_stability_rejects_incomplete_repeat_count(tmp_path: Path):
    root = tmp_path / "reports"
    root.mkdir()
    (root / "one.json").write_text(
        json.dumps(make_report(root, "case", "run", True, 100)),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="no case has at least 5 repeats"):
        analyze_stability(reports_dir=root, k=5)
