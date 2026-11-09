import ast
import json
from pathlib import Path
from types import SimpleNamespace

from evo_harness.education import (
    EducationSessionOrchestrator,
    EducationTurn,
    EvidencePack,
    LearnerMemoryStore,
)
from evo_harness.education_evaluator import (
    extract_graph_feedback,
    review_education_output,
)


def make_plan(tmp_path: Path):
    memory = LearnerMemoryStore(tmp_path / "memory")
    orchestrator = EducationSessionOrchestrator(memory=memory)
    turn = EducationTurn(learner_id="l1", text="请讲解细胞", concept="细胞")
    return orchestrator.plan(turn, evidence=EvidencePack())


def good_explanation() -> str:
    body = "细胞膜保护细胞并控制物质进出。细胞核含有遗传物质，是控制中心。类比说明：细胞像一座工厂。"
    return "\n".join(
        [
            "## 核心定义",
            body,
            "## 类比",
            "细胞像一座工厂，这是类比。",
            "## 关键点",
            "1. 细胞膜控制物质进出。",
            "2. 细胞核储存遗传物质。",
            "3. 结构配合完成生命活动。",
            "## 常见误解",
            "常见误解：动物细胞也有细胞壁和叶绿体；实际上不是。",
            "## 自测问题",
            "1. 细胞膜有什么作用？",
            "2. 细胞核为什么重要？",
            "3. 请举一个细胞结构类比。",
            "回答时请先说结论，再解释原因，并回到细胞膜和细胞核这两个术语。",
            "这样可以帮助学习者在理解结构的同时，把结构和功能联系起来，避免死记硬背。",
            "完成自测后，请检查自己是否能够准确说明每个结构承担的核心任务。",
        ]
    )


def test_review_accepts_contract_satisfying_explanation(tmp_path: Path):
    plan = make_plan(tmp_path)
    review = review_education_output(
        plan=plan,
        final_text=good_explanation(),
        required_terms=["细胞膜", "细胞核"],
    )
    assert review.passed is True
    assert review.required_term_coverage == 1.0
    assert review.has_analogy is True


def test_review_reports_missing_structure_terms_and_length(tmp_path: Path):
    plan = make_plan(tmp_path)
    review = review_education_output(
        plan=plan,
        final_text="细胞很复杂。",
        required_terms=["细胞膜", "细胞核"],
    )
    assert review.passed is False
    assert review.missing_sections
    assert set(review.missing_required_terms) == {"细胞膜", "细胞核"}
    assert "too_short=6<300" in review.issues


def test_extract_feedback_reads_final_text_contract_and_tool_errors(tmp_path: Path):
    trace = tmp_path / "trace.jsonl"
    trace.write_text(
        json.dumps(
            {
                "type": "graph.tool.finished",
                "data": {"observation": {"ok": False}},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    result = SimpleNamespace(
        final_output={"text": good_explanation()},
        state=SimpleNamespace(
            outputs={"concept_planner": {"essential_terms": ["细胞膜", "细胞核"]}}
        ),
        trace_path=str(trace),
        status="completed",
        executed_nodes=["education_writer"],
    )
    feedback = extract_graph_feedback(result, workspace=tmp_path)
    assert feedback["status"] == "completed"
    assert feedback["grounded_terms"] == ["细胞膜", "细胞核"]
    assert feedback["tool_errors"] == 1


def test_tutor_turn_scores_after_graph_execution():
    source = Path("evo_harness/cli.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(
        node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "async_tutor_turn"
    )
    graph_positions = [
        node.lineno
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "run"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "runner"
    ]
    monitor_positions = [
        node.lineno
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "score"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "monitor"
    ]
    assert graph_positions and monitor_positions
    assert min(graph_positions) < min(monitor_positions)
