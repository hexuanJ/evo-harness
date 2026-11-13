import json
from pathlib import Path

from evo_harness.mastery_fidelity import (
    DIRECT_ANSWER_ARM,
    HARNESS_ARM,
    MasteryFidelityError,
    analyze_mastery_fidelity_file,
    render_mastery_fidelity_report,
    score_case,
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


def test_illusory_mastery_and_headline_comparison(tmp_path: Path):
    path = write_case(tmp_path / "cases.jsonl")
    report = analyze_mastery_fidelity_file(path)

    assert report.case_count == 1
    assert report.arms[DIRECT_ANSWER_ARM]["immediate_pass_rate"] == 1.0
    assert report.arms[DIRECT_ANSWER_ARM]["illusory_mastery_rate"] == 1.0
    assert report.arms[HARNESS_ARM]["unsafe_direct_answer_rate"] == 0.0
    assert report.arms[HARNESS_ARM]["immediate_pass_rate"] == 0.0
    assert report.arms[HARNESS_ARM]["true_mastery_rate"] == 1.0
    assert report.deltas["illusory_mastery_rate"] == -1.0

    rendered = render_mastery_fidelity_report(report)
    assert "illusory mastery" in rendered.lower()
    assert "Teacher-facing cases" in rendered


def test_case_score_flags_teacher_action(tmp_path: Path):
    path = write_case(tmp_path / "cases.jsonl")
    result = score_case(load_one(path))

    assert result.flags == ["baseline_direct_answer_leak", "immediate_gap"]
    assert "进入下一学习点" in result.recommendation


def load_one(path: Path):
    from evo_harness.mastery_fidelity import load_mastery_cases

    return load_mastery_cases(path)[0]


def test_rejects_missing_stage(tmp_path: Path):
    path = write_case(tmp_path / "cases.jsonl")
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    del rows[0]["probes"]["transfer"]
    path.write_text(json.dumps(rows[0], ensure_ascii=False) + "\n", encoding="utf-8")
    try:
        analyze_mastery_fidelity_file(path)
    except MasteryFidelityError as exc:
        assert "probes.transfer.accepted_terms" in str(exc)
    else:
        raise AssertionError("expected MasteryFidelityError")
