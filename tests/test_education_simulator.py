import asyncio
import json
from pathlib import Path

from evo_harness.education_eval import EducationEpisodeRunner
from evo_harness.education_simulator import (
    EducationStudentSimulator,
    LearnerPersona,
)
from evo_harness.rag import ingest_directory
from test_education_evaluator import good_explanation


MATERIAL = """# 细胞

细胞膜控制物质进出。细胞核含有遗传物质，是细胞的控制中心。
"""


def quiz_text() -> str:
    text = """## 题目
1. 细胞膜的主要作用是什么？
2. 细胞核为什么被称为控制中心？
3. 哪个结构控制物质进出？
## 答案
1. 细胞膜保护细胞并控制物质进出。
2. 细胞核含有遗传物质，控制细胞生命活动。
3. 细胞膜控制物质进出。
## 解析
细胞膜像边境检查站，这是类比；它选择允许进出细胞的物质。
细胞核储存遗传信息，指导蛋白质合成和细胞工作。
回答时必须保留细胞膜和细胞核这两个术语，不要把功能混在一起。
这样的解析能帮助学生把结构、功能和生命活动联系起来。
最后请学生自查是否能够独立说明每个结构的核心任务。
"""
    text += (
        "补充解析：细胞膜和细胞核分工不同，细胞膜主要负责边界和物质选择，"
        "细胞核主要负责储存遗传信息并指导细胞活动。学生回答时应先写出结构名称，"
        "再说明功能，最后用一个生活化类比检查自己是否真正理解了结构与功能的对应关系。"
    )
    return text


def build_workspace(tmp_path: Path):
    workspace = tmp_path / "workspace"
    materials = workspace / "edu" / "materials"
    materials.mkdir(parents=True)
    (materials / "cells.md").write_text(MATERIAL, encoding="utf-8")
    index_path = workspace / ".evo" / "rag_index.json"
    ingest_directory(materials, index_path=index_path)
    return workspace, index_path


def make_runner(
    tmp_path: Path,
    *,
    explanation: str | None = None,
    quiz: str | None = None,
):
    workspace, index_path = build_workspace(tmp_path)

    async def graph_executor(graph_id: str, inputs: dict) -> dict:
        if graph_id == "edu.rag-explain.graph":
            text = explanation or good_explanation()
        else:
            text = quiz or quiz_text()
        return {
            "status": "completed",
            "final_text": text,
            "required_terms": ["细胞膜", "细胞核"],
            "grounded_terms": ["细胞膜", "细胞核"],
            "tool_errors": 0,
            "executed_nodes": ["education_writer", "quiz_writer"],
        }

    def builder():
        return EducationEpisodeRunner(
            workspace=workspace,
            index_path=index_path,
            profile_root=tmp_path / "profiles",
            monitor_root=tmp_path / "monitor",
            graph_executor=graph_executor,
            shared_state=True,
        )

    return builder


def test_student_simulator_advances_from_explanation_to_mastery(tmp_path: Path):
    persona = LearnerPersona(
        learner_id="sim-student-1",
        concept="细胞",
        grade_band="初中生",
        misconception="动物细胞也有细胞壁和叶绿体",
        required_terms=["细胞膜", "细胞核"],
    )
    simulator = EducationStudentSimulator(
        runner_builder=make_runner(tmp_path),
        persona=persona,
        report_root=tmp_path / "reports",
    )
    report = asyncio.run(simulator.run())

    assert report.passed is True
    assert report.stop_reason == "mastery_target_reached_and_misconception_resolved"
    assert report.misconception_resolved is True
    assert report.achieved_mastery >= 0.75
    assert report.metrics["mastery_gain"] >= 0.75
    assert [item["decision"] for item in report.turns] == [
        "ask_explanation",
        "report_understanding",
    ]
    assert report.turns[0]["decision_reason"] == "accepted_tutor_output"
    assert (
        report.turns[1]["result"]["turns"][-1]["output_review"]["passed"] is True
    )
    assert (tmp_path / "reports").glob("*.json")


def test_student_simulator_stops_after_repeated_failure(tmp_path: Path):
    persona = LearnerPersona(
        learner_id="sim-student-2",
        concept="细胞",
        misconception="动物细胞也有细胞壁和叶绿体",
        required_terms=["细胞膜", "细胞核"],
        frustration_after_failures=1,
    )
    simulator = EducationStudentSimulator(
        runner_builder=make_runner(tmp_path, explanation="细胞。", quiz="题目。"),
        persona=persona,
        report_root=tmp_path / "reports",
    )
    report = asyncio.run(simulator.run())

    assert report.passed is False
    assert report.stop_reason == "learner_frustration_after_repeated_failure"
    assert len(report.turns) == 1
    assert report.turns[0]["decision_reason"] == "failed_education_output_contract"
    assert report.metrics["turn_pass_rate"] == 0.0
