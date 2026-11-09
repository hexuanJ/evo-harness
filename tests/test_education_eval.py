import asyncio
import json
from pathlib import Path

from evo_harness.education_eval import (
    EducationEpisodeRunner,
    load_episode_spec,
    render_episode_report,
)
from evo_harness.education_rubric import TeacherRubricJudge
from evo_harness.rag import ingest_directory
from test_education_evaluator import good_explanation


MATERIAL = """# 细胞

细胞膜控制物质进出。细胞核含有遗传物质。
"""


class FakeTeacherJudge:
    model = "teacher-fake"

    def __init__(self, score: float):
        self.score = score

    async def chat(self, messages, tools=None, temperature=0.0):
        names = [
            "conceptual_correctness",
            "pedagogical_clarity",
            "grade_band_fit",
            "misconception_handling",
            "learner_engagement",
            "evidence_grounding",
        ]
        return {
            "content": json.dumps(
                {
                    "dimensions": {name: self.score for name in names},
                    "red_flags": [],
                    "recommendations": [],
                    "evidence_quote": "细胞核含有遗传物质",
                },
                ensure_ascii=False,
            )
        }


def test_education_episode_runner_scores_memory_and_retrieval(tmp_path: Path):
    workspace = tmp_path / "workspace"
    materials = workspace / "edu" / "materials"
    materials.mkdir(parents=True)
    (materials / "cells.md").write_text(MATERIAL, encoding="utf-8")
    index_path = workspace / ".evo" / "rag_index.json"
    ingest_directory(materials, index_path=index_path)

    spec_path = tmp_path / "episode.json"
    spec_path.write_text(
        json.dumps(
            {
                "episode_id": "episode-1",
                "learner_id": "learner-1",
                "grade_band": "初中生",
                "turns": [
                    {
                        "turn_id": "ask",
                        "text": "请讲解细胞",
                        "concept": "细胞",
                        "expected_intent": "request_explanation",
                        "expected_graph_id": "edu.rag-explain.graph",
                        "require_evidence": True,
                        "required_evidence_terms": ["细胞膜", "细胞核"],
                    },
                    {
                        "turn_id": "understood",
                        "text": "现在懂了",
                        "concept": "细胞",
                        "expected_intent": "report_understanding",
                        "expect_misconception_resolved": True,
                        "expected_mastery_min": 0.75,
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    spec = load_episode_spec(spec_path)
    runner = EducationEpisodeRunner(
        workspace=workspace,
        index_path=index_path,
        profile_root=tmp_path / "profiles",
        monitor_root=tmp_path / "monitor",
    )
    result = asyncio.run(runner.run(spec))

    assert result.passed is True
    assert result.passed_turns == 2
    assert result.metrics["intent_accuracy"] == 1.0
    assert result.metrics["average_retrieval_recall"] == 1.0
    assert "Episode passed: `True`" in render_episode_report(result)


def test_education_episode_checks_post_execution_output_contract(tmp_path: Path):
    workspace = tmp_path / "workspace"
    materials = workspace / "edu" / "materials"
    materials.mkdir(parents=True)
    (materials / "cells.md").write_text(MATERIAL, encoding="utf-8")
    index_path = workspace / ".evo" / "rag_index.json"
    ingest_directory(materials, index_path=index_path)
    spec_path = tmp_path / "episode.json"
    spec_path.write_text(
        json.dumps(
            {
                "episode_id": "episode-output",
                "learner_id": "learner-output",
                "grade_band": "初中生",
                "turns": [
                    {
                        "turn_id": "ask",
                        "text": "请讲解细胞",
                        "concept": "细胞",
                        "execute_graph": True,
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    async def bad_graph_executor(graph_id: str, inputs: dict) -> dict:
        return {
            "status": "completed",
            "final_text": "细胞。",
            "required_terms": ["细胞膜", "细胞核"],
            "grounded_terms": [],
            "tool_errors": 0,
            "executed_nodes": ["education_writer"],
        }

    runner = EducationEpisodeRunner(
        workspace=workspace,
        index_path=index_path,
        profile_root=tmp_path / "profiles",
        monitor_root=tmp_path / "monitor",
        graph_executor=bad_graph_executor,
    )
    result = asyncio.run(runner.run(load_episode_spec(spec_path)))
    assert result.metrics["output_contract_pass_rate"] == 0.0
    assert result.turns[0].checks["output_contract_correct"] is False
    assert result.turns[0].output_review is not None
    assert result.turns[0].output_review["missing_sections"]


def test_education_episode_runs_teacher_judge(tmp_path: Path):
    workspace = tmp_path / "workspace"
    materials = workspace / "edu" / "materials"
    materials.mkdir(parents=True)
    (materials / "cells.md").write_text(MATERIAL, encoding="utf-8")
    index_path = workspace / ".evo" / "rag_index.json"
    ingest_directory(materials, index_path=index_path)
    spec_path = tmp_path / "episode.json"
    spec_path.write_text(
        json.dumps(
            {
                "episode_id": "episode-teacher",
                "learner_id": "learner-teacher",
                "grade_band": "初中生",
                "turns": [
                    {
                        "turn_id": "ask",
                        "text": "请讲解细胞",
                        "concept": "细胞",
                        "execute_graph": True,
                        "min_monitor_score": 0.0,
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    async def graph_executor(graph_id: str, inputs: dict) -> dict:
        return {
            "status": "completed",
            "final_text": good_explanation(),
            "required_terms": ["细胞膜", "细胞核"],
            "grounded_terms": ["细胞膜", "细胞核"],
            "tool_errors": 0,
            "executed_nodes": ["education_writer"],
        }

    runner = EducationEpisodeRunner(
        workspace=workspace,
        index_path=index_path,
        profile_root=tmp_path / "profiles",
        monitor_root=tmp_path / "monitor",
        graph_executor=graph_executor,
        teacher_judge=TeacherRubricJudge(FakeTeacherJudge(0.8), tmp_path / "judge"),
    )
    result = asyncio.run(runner.run(load_episode_spec(spec_path)))
    assert result.metrics["teacher_judge_pass_rate"] == 1.0
    assert result.metrics["average_teacher_judge_score"] > 0.75
    assert result.turns[0].checks["teacher_judge_correct"] is True
    assert result.turns[0].teacher_review["dimensions"]
