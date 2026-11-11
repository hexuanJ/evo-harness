from evo_harness.pedagogy import (
    BayesianKnowledgeTracing,
    HintLadder,
    PrerequisiteGate,
    build_misconception_record,
    classify_mathtutor_task,
)


def test_bkt_updates_probability_and_explains_change():
    bkt = BayesianKnowledgeTracing()
    skill = bkt.skill("细胞", prior=0.2)
    before = skill.probability_known
    result = skill.update(correct=True)

    assert skill.probability_known > before
    assert result["correct"] is True
    assert result["delta"] > 0
    assert result["posterior"] >= before * 0.9 / (
        before * 0.9 + (1 - before) * 0.2
    ) - 1e-6


def test_hint_ladder_preserves_struggle_until_final_level():
    first = HintLadder.plan(hint_depth=0)
    fourth = HintLadder.plan(hint_depth=3)
    bottom = HintLadder.plan(hint_depth=4)
    constrained = HintLadder.plan(hint_depth=3, unresolved_misconceptions=1)

    assert first["level_name"] == "nudge"
    assert fourth["level_name"] == "partial_steps"
    assert fourth["productive_struggle_preserved"] is True
    assert bottom["bottom_out"] is True
    assert constrained["delivered_depth"] == 3


def test_prerequisite_gate_uses_exact_concept_and_mastery():
    gate = PrerequisiteGate({"细胞分裂": ("细胞",)})
    assert gate.missing("细胞分裂", {}) == ["细胞"]
    assert gate.missing("细胞分裂", {"细胞": 0.89}) == ["细胞"]
    assert gate.missing("细胞分裂", {"细胞": 0.90}) == []
    assert gate.missing("细胞", {}) == []


def test_misconception_becomes_structured_remediation_record():
    record = build_misconception_record(
        concept="细胞",
        statement="动物细胞也有细胞壁和叶绿体",
        source_example="我以为动物细胞也有细胞壁",
    )
    assert record.root_cause == "confuses_plant_and_animal_cells"
    assert record.status == "active"
    assert "contrast_table" in record.remediation
    assert record.misconception_id.startswith("mcp-")


def test_mathtutor_task_separates_solving_from_pedagogy():
    assert (
        classify_mathtutor_task("请解释光合作用", intent="request_explanation")
        == "problem_solving"
    )
    assert (
        classify_mathtutor_task("不要直接给答案，请提问引导", intent="request_socratic")
        == "socratic_questioning"
    )
    assert (
        classify_mathtutor_task("错在哪一步", intent=None)
        == "student_mistake_location"
    )


def test_bkt_grid_calibration_is_reproducible():
    tracer = BayesianKnowledgeTracing()
    first = tracer.calibrate({"cells": [True, False, True]})
    second = tracer.calibrate({"cells": [True, False, True]})
    assert first == second
    assert second["observations"] == 3
    assert second["method"] == "grid_search"
