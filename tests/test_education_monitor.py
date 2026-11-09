from pathlib import Path

from evo_harness.education import (
    EducationSessionOrchestrator,
    EducationTurn,
    EvidencePack,
    LearnerMemoryStore,
)
from evo_harness.education_monitor import EducationOnlineMonitor
from evo_harness.education_evaluator import review_education_output


def make_plan(tmp_path: Path) -> EducationPlan:
    memory = LearnerMemoryStore(tmp_path / "memory")
    orchestrator = EducationSessionOrchestrator(memory=memory)
    turn = EducationTurn(learner_id="l1", text="请讲解细胞", concept="细胞")
    return orchestrator.plan(turn, evidence=EvidencePack())


def test_monitor_scores_weak_evidence_and_emits_lesson(tmp_path: Path):
    memory = LearnerMemoryStore(tmp_path / "memory")
    orchestrator = EducationSessionOrchestrator(memory=memory)
    turn = EducationTurn(learner_id="l1", text="请讲解细胞", concept="细胞")
    plan = orchestrator.plan(turn, evidence=EvidencePack())
    monitor = EducationOnlineMonitor(tmp_path / "monitor")

    score = monitor.score(turn, plan, final_text="答案是细胞。")

    assert score.dimensions["evidence"] < 1.0
    assert "weak_evidence" in score.flags
    assert any(
        lesson["lesson"] == "increase_retrieval_budget_or_query_expansion"
        for lesson in score.lessons
    )
    assert monitor.scores()[-1]["score_id"] == score.score_id


def test_monitor_detects_confusion_and_simplification(tmp_path: Path):
    memory = LearnerMemoryStore(tmp_path / "memory")
    orchestrator = EducationSessionOrchestrator(memory=memory)
    turn = EducationTurn(
        learner_id="l1",
        text="概念：光合作用\n还是不懂，越来越乱",
        concept="光合作用",
    )
    plan = orchestrator.plan(turn, evidence=EvidencePack())
    monitor = EducationOnlineMonitor(tmp_path / "monitor")
    score = monitor.score(turn, plan, final_text="太复杂了。")

    assert score.dimensions["learner_state"] <= 0.4
    assert "learner_confusion" in score.flags
    assert "simplify_language" in score.interventions
    assert any(
        lesson["lesson"] == "prefer_scaffold_before_full_explanation"
        for lesson in score.lessons
    )


def test_monitor_ingests_post_execution_output_review(tmp_path: Path):
    memory = LearnerMemoryStore(tmp_path / "memory")
    orchestrator = EducationSessionOrchestrator(memory=memory)
    turn = EducationTurn(learner_id="l1", text="请讲解细胞", concept="细胞")
    plan = orchestrator.plan(turn, evidence=EvidencePack())
    bad_review = review_education_output(
        plan=plan,
        final_text="细胞。",
        required_terms=["细胞膜", "细胞核"],
    )
    monitor = EducationOnlineMonitor(tmp_path / "monitor")
    score = monitor.score(
        turn,
        plan,
        final_text="细胞。",
        output_review=bad_review,
    )
    assert "weak_grounding" in score.flags
    assert "poor_pedagogical_structure" in score.flags
    assert "underdeveloped_answer" in score.flags
    assert "incomplete_teaching_moves" in score.flags
    assert score.dimensions["evidence"] <= 0.5
    assert score.dimensions["pedagogy"] <= 0.4
    assert any(
        lesson["lesson"] == "tighten_focus_terms_and_required_term_checking"
        for lesson in score.lessons
    )
