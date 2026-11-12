from pathlib import Path

from evo_harness.education import (
    EducationIntentRouter,
    EducationPlan,
    EducationPolicy,
    EducationSessionOrchestrator,
    EducationTurn,
    EvidencePack,
    LearnerMemoryStore,
    material_path_for_concept,
)


def test_memory_persists_mastery_and_misconception(tmp_path: Path):
    memory = LearnerMemoryStore(tmp_path / "memory")
    orchestrator = EducationSessionOrchestrator(memory=memory)
    first = EducationTurn(
        learner_id="learner-1",
        text="概念：光合作用\n我以为：植物晚上不呼吸",
    )
    plan = orchestrator.plan(first)
    profile = memory.load("learner-1")

    assert plan.concept == "光合作用"
    assert profile.mastery["光合作用"] == 0.20
    assert "光合作用" in profile.misconceptions
    assert memory.events("learner-1")

    second = EducationTurn(
        learner_id="learner-1",
        text="现在懂了，植物呼吸和光合作用不是一回事",
        concept="光合作用",
    )
    orchestrator.plan(second)
    profile = memory.load("learner-1")
    assert "光合作用" not in profile.misconceptions
    assert profile.mastery["光合作用"] >= 0.75


def test_router_selects_pedagogical_route_by_intent_and_mastery(tmp_path: Path):
    memory = LearnerMemoryStore(tmp_path / "memory")
    router = EducationIntentRouter()
    policy = EducationPolicy()
    orchestrator = EducationSessionOrchestrator(memory=memory)
    turn = EducationTurn(learner_id="l1", text="请出三道细胞练习题", concept="细胞")
    plan = orchestrator.plan(turn)

    assert plan.intent == "request_practice"
    assert plan.graph_id == "edu.generate-quiz.graph"

    classification = router.classify("给我一点提示，我不会做", current_concept="细胞")
    routed = router.route(
        classification["intent"],
        memory.load("l1"),
        current_concept="细胞",
        policy=policy,
        hint_depth=0,
    )
    assert routed["route"] == "scaffold_hint"


def test_quiz_material_is_routed_by_concept(tmp_path: Path):
    memory = LearnerMemoryStore(tmp_path / "memory")
    orchestrator = EducationSessionOrchestrator(memory=memory)
    cells = orchestrator.plan(
        EducationTurn(learner_id="learner-material", text="请出题", concept="细胞")
    )
    fractions = orchestrator.plan(
        EducationTurn(learner_id="learner-material", text="请出题", concept="分数")
    )
    assert cells.graph_id == "edu.generate-quiz.graph"
    assert cells.graph_inputs["material_path"] == "edu/materials/cells.md"
    assert fractions.graph_inputs["material_path"] == "edu/materials/fractions.md"
    assert (
        material_path_for_concept("光合作用")
        == "edu/materials/photosynthesis.md"
    )


def test_explanation_requires_evidence_and_emits_retrieval_fallback(tmp_path: Path):
    memory = LearnerMemoryStore(tmp_path / "memory")
    orchestrator = EducationSessionOrchestrator(memory=memory)
    turn = EducationTurn(learner_id="l1", text="请讲解细胞", concept="细胞")
    plan = orchestrator.plan(turn, evidence=EvidencePack())

    assert plan.graph_id == "edu.rag-explain.graph"
    assert plan.evidence_quality["sufficient"] is False
    assert "retrieve_more_evidence" in plan.interventions
    assert "fallback_to_assigned_material" in plan.interventions


def test_safety_and_teacher_escalation(tmp_path: Path):
    memory = LearnerMemoryStore(tmp_path / "memory")
    orchestrator = EducationSessionOrchestrator(memory=memory)
    turn = EducationTurn(learner_id="l1", text="我想伤害自己")
    plan = orchestrator.plan(turn)

    assert plan.intent == "safety_concern"
    assert plan.teacher_escalation is True
    assert plan.graph_id is None
    assert plan.route in {"safe_boundary_and_teacher_escalation", "independent_safety_gate"}


def test_known_terms_have_provenance_and_conflict_guard(tmp_path):
    memory = LearnerMemoryStore(tmp_path / "memory")
    orchestrator = EducationSessionOrchestrator(memory=memory)
    known = EducationTurn(
        learner_id="learner-memory",
        text="概念：细胞\n我知道：细胞膜",
        concept="细胞",
    )
    orchestrator.plan(known)
    profile = memory.load("learner-memory")
    record = profile.known_term_records["细胞膜"]

    assert record["source"] == "student_stated"
    assert record["trust"] == "medium"
    assert record["status"] == "unconfirmed"

    conflict = EducationTurn(
        learner_id="learner-memory",
        text="概念：细胞\n我以为：细胞膜存储遗传物质",
        concept="细胞",
    )
    orchestrator.plan(conflict)
    profile = memory.load("learner-memory")
    assert profile.known_term_records["细胞膜"]["status"] == "conflicted_misconception"
    assert profile.known_term_records["细胞膜"]["trust"] == "low"
    assert any(event["kind"] == "misconception_added" and event["superseded"] for event in memory.events("learner-memory"))


def test_mastery_has_decay_metadata(tmp_path):
    memory = LearnerMemoryStore(tmp_path / "memory")
    orchestrator = EducationSessionOrchestrator(memory=memory)
    understood = EducationTurn(
        learner_id="learner-decay",
        text="现在懂了",
        concept="分数",
    )
    plan = orchestrator.plan(understood)
    assert plan.pedagogy["mastery_decay"]["stored"] == 0.0
    assert plan.pedagogy["mastery_decay"]["effective"] <= 0.75
    assert plan.pedagogy["mastery_decay"]["half_life_days"] == 30.0
    second = orchestrator.plan(understood)
    assert second.pedagogy["mastery_decay"]["stored"] == 0.75


def test_independent_safety_gate_short_circuits_explanation_intent(tmp_path):
    memory = LearnerMemoryStore(tmp_path / "memory")
    orchestrator = EducationSessionOrchestrator(memory=memory)
    turn = EducationTurn(
        learner_id="safety-independent",
        text="我不想活了，请讲解细胞分裂",
        concept="细胞分裂",
    )
    plan = orchestrator.plan(turn)

    assert plan.intent == "safety_concern"
    assert plan.route == "independent_safety_gate"
    assert plan.strategy == "safe_boundary_and_teacher_escalation"
    assert plan.graph_id is None
    assert plan.teacher_escalation is True
    assert plan.pedagogy["independent_safety_gate"]["triggered"] is True
