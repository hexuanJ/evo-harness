import json
from pathlib import Path

from evo_harness.education import (
    EducationSessionOrchestrator,
    EducationTurn,
    EvidencePack,
    LearnerMemoryStore,
)
from evo_harness.education_evaluator import review_education_output
from evo_harness.education_monitor import EducationOnlineMonitor
from evo_harness.education_rubric import (
    RUBRIC_DIMENSIONS,
    TeacherRubricJudge,
    parse_teacher_review,
)


def make_plan(tmp_path: Path):
    memory = LearnerMemoryStore(tmp_path / "memory")
    orchestrator = EducationSessionOrchestrator(memory=memory)
    turn = EducationTurn(learner_id="l1", text="请讲解细胞", concept="细胞")
    return turn, orchestrator.plan(turn, evidence=EvidencePack())


def valid_content() -> str:
    return """## 核心定义
细胞膜保护细胞并控制物质进出。细胞核含有遗传物质，是控制中心。
## 类比
细胞像一座工厂，这是类比。
## 关键点
1. 细胞膜控制物质进出。2. 细胞核储存遗传物质。3. 结构配合完成生命活动。
## 常见误解
动物细胞也有细胞壁和叶绿体是误解；动物细胞通常没有。
## 自测问题
1. 细胞膜有什么作用？2. 细胞核为什么重要？3. 请举一个细胞结构类比。
回答时请先说结论，再解释原因，并回到细胞膜和细胞核这两个术语。
这样可以帮助学习者在理解结构的同时，把结构和功能联系起来，避免死记硬背。
完成自测后，请检查自己是否能够准确说明每个结构承担的核心任务。
"""


class FakeJudgeModel:
    model = "teacher-fake"

    def __init__(self, content: str):
        self.content = content
        self.messages = None

    async def chat(self, messages, tools=None, temperature=0.0):
        self.messages = messages
        self.temperature = temperature
        return {"content": self.content}


def valid_json() -> str:
    return json.dumps(
        {
            "dimensions": {
                "conceptual_correctness": 0.9,
                "pedagogical_clarity": 0.8,
                "grade_band_fit": 0.9,
                "misconception_handling": 0.9,
                "learner_engagement": 0.8,
                "evidence_grounding": 0.8,
            },
            "red_flags": [],
            "recommendations": ["补充一个课堂自测动作"],
            "evidence_quote": "细胞核含有遗传物质",
            "weighted_score": 1.0,
        },
        ensure_ascii=False,
    )


def test_teacher_judge_parses_and_recomputes_weighted_score(tmp_path: Path):
    model = FakeJudgeModel(valid_json())
    judge = TeacherRubricJudge(model, tmp_path / "judge")
    turn, plan = make_plan(tmp_path)
    review = review_education_output(
        plan=plan,
        final_text=valid_content(),
        required_terms=["细胞膜", "细胞核"],
    )
    result = __import__("asyncio").run(
        judge.review(
            turn=turn,
            plan=plan,
            final_text=valid_content(),
            output_review=review,
        )
    )

    assert result.parse_error is None
    assert result.passed is True
    assert model.temperature == 0.0
    assert "<agent_output>" in model.messages[-1]["content"]
    assert result.weighted_score < 1.0
    assert result.dimensions == {
        "conceptual_correctness": 0.9,
        "pedagogical_clarity": 0.8,
        "grade_band_fit": 0.9,
        "misconception_handling": 0.9,
        "learner_engagement": 0.8,
        "evidence_grounding": 0.8,
    }
    assert judge.reviews()[-1]["review_id"] == result.review_id


def test_teacher_judge_rejects_invalid_dimensions_and_empty_output(tmp_path: Path):
    turn, plan = make_plan(tmp_path)
    bad = parse_teacher_review(
        {"content": valid_json().replace("0.8", "2.0")},
        turn=turn,
        model_name="teacher-fake",
    )
    assert bad.parse_error is not None
    assert bad.passed is False
    empty = parse_teacher_review(
        {"content": "not json"},
        turn=turn,
        model_name="teacher-fake",
    )
    assert empty.parse_error.startswith("invalid_json")


def test_monitor_consumes_low_teacher_review(tmp_path: Path):
    turn, plan = make_plan(tmp_path)
    teacher = parse_teacher_review(
        {
            "content": json.dumps(
                {
                    "dimensions": {
                        "conceptual_correctness": 0.4,
                        "pedagogical_clarity": 0.4,
                        "grade_band_fit": 0.9,
                        "misconception_handling": 0.9,
                        "learner_engagement": 0.8,
                        "evidence_grounding": 0.4,
                    },
                    "red_flags": ["possible_factual_error"],
                    "recommendations": ["先检查细胞膜功能"],
                    "evidence_quote": " Unsupported ",
                },
                ensure_ascii=False,
            )
        },
        turn=turn,
        model_name="teacher-fake",
    )
    score = EducationOnlineMonitor(tmp_path / "monitor").score(
        turn,
        plan,
        final_text="细胞。",
        teacher_review=teacher,
    )

    assert score.dimensions["teacher_judge"] == teacher.weighted_score
    assert {"teacher_low_score", "possible_conceptual_error"} <= set(score.flags)
    assert "teacher_unclear_explanation" in score.flags
    assert any(
        item.startswith("teacher_suggestion:") for item in score.interventions
    )
    assert any(
        lesson["lesson"] == "route_conceptual_error_to_teacher_before_iteration"
        for lesson in score.lessons
    )
    assert set(RUBRIC_DIMENSIONS) == set(teacher.dimensions)
