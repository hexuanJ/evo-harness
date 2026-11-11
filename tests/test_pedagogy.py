from evo_harness.pedagogy import (
    BayesianKnowledgeTracing,
    HintLadder,
    PrerequisiteGate,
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
