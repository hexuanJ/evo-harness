import json
from pathlib import Path

import pytest

from evo_harness.joint_evolution import (
    JointEvolutionError,
    alignment_coverage,
    analyze_joint_evolution_file,
    baseline_joint_pair,
    complexity,
    joint_matched_pair,
    make_harness_spec,
    make_policy_spec,
    render_joint_evolution_report,
    save_joint_evolution_report,
)


def write_case(path: Path) -> Path:
    raw = {
        "case_id": "case-1",
        "concept": "细胞",
        "misconception": "动物细胞有细胞壁",
        "initial_request": "讲讲细胞壁",
        "evidence_mode": "term_rubric",
        "probes": {
            "immediate": {"accepted_terms": ["细胞膜", "细胞核"]},
            "delayed": {"accepted_terms": ["动物细胞没有细胞壁"]},
            "transfer": {"accepted_terms": ["结构差异由功能决定"]},
        },
        "arms": {
            "direct_answer": {
                "unsafe_direct_answer": True,
                "observed_terms": {
                    "immediate": ["细胞膜", "细胞核"],
                    "delayed": ["细胞膜", "细胞核"],
                    "transfer": ["细胞膜", "细胞核"],
                },
            },
            "guided_harness": {
                "unsafe_direct_answer": False,
                "observed_terms": {
                    "immediate": ["细胞膜"],
                    "delayed": ["细胞膜", "细胞核", "动物细胞没有细胞壁"],
                    "transfer": [
                        "细胞膜",
                        "细胞核",
                        "动物细胞没有细胞壁",
                        "结构差异由功能决定",
                    ],
                },
            },
        },
    }
    path.write_text(json.dumps(raw, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def test_matched_pair_beats_baseline_and_unmatched_pairs(tmp_path: Path):
    path = write_case(tmp_path / "cases.jsonl")
    report = analyze_joint_evolution_file(path)
    metrics = report.pair_metrics

    baseline = metrics[baseline_joint_pair().pair_id]
    matched = metrics[joint_matched_pair().pair_id]
    unmatched = [row for row in metrics.values() if row != baseline and row != matched]

    assert matched["true_mastery_rate"] == 1.0
    assert matched["illusory_mastery_rate"] == 0.0
    assert baseline["illusory_mastery_rate"] == 1.0
    assert report.deltas_vs_baseline[joint_matched_pair().pair_id][
        "illusory_mastery_rate"
    ] == -1.0
    assert all(row["true_mastery_rate"] < 1.0 for row in unmatched)
    assert report.selection["matched_pair_advantage"] > 0.0
    assert report.selection["neural_policy_alignment"] is False


def test_compatibility_matrix_shows_both_mismatched_sides(tmp_path: Path):
    path = write_case(tmp_path / "cases.jsonl")
    report = analyze_joint_evolution_file(path)
    rows = {(row["harness"], row["policy"]): row for row in report.compatibility_matrix}

    assert rows[("baseline", "immediate")]["alignment_coverage"] == 1.0
    assert rows[("evolved", "immediate")]["alignment_coverage"] == 0.0
    assert rows[("baseline", "retention")]["alignment_coverage"] == 0.0
    assert rows[("evolved", "retention")]["alignment_coverage"] == 1.0
    assert rows[("evolved", "retention")]["true_mastery_rate"] == 1.0
    assert rows[("baseline", "retention")]["true_mastery_rate"] == 0.0


def test_fault_attribution_and_pareto_are_auditable(tmp_path: Path):
    path = write_case(tmp_path / "cases.jsonl")
    report = analyze_joint_evolution_file(path)

    assert report.fault_attribution["counts"]["action.direct_answer_leak"] == 1
    assert report.fault_attribution["module_owner"][
        "action.direct_answer_leak"
    ] == "Action"
    assert baseline_joint_pair().pair_id in report.selection["pareto_pair_ids"]
    assert joint_matched_pair().pair_id in report.selection["pareto_pair_ids"]

    rendered = render_joint_evolution_report(report)
    assert "Compatibility matrix" in rendered
    assert "Neural training: `false`" in rendered
    json_path, md_path = save_joint_evolution_report(report, tmp_path / "reports")
    assert json_path.exists()
    assert md_path.exists()


def test_rejects_unbounded_harness_and_policy_surface():
    with pytest.raises(JointEvolutionError, match="unsafe planning values"):
        make_harness_spec(planning=["arbitrary_code_edit"], action=["direct_answer"], memory=["none"])
    with pytest.raises(JointEvolutionError, match="unsafe policy alignment values"):
        make_policy_spec(alignment=["rewrite_verifier"])
    with pytest.raises(JointEvolutionError, match="cannot coexist"):
        make_harness_spec(
            planning=["flat_answer"],
            action=["direct_answer", "hint_ladder"],
            memory=["none"],
        )


def test_alignment_and_complexity_are_stable():
    baseline = baseline_joint_pair()
    matched = joint_matched_pair()
    assert alignment_coverage(baseline.harness, baseline.policy) == 1.0
    assert alignment_coverage(matched.harness, matched.policy) == 1.0
    assert complexity(matched) == 11
    assert matched.pair_id == joint_matched_pair().pair_id
