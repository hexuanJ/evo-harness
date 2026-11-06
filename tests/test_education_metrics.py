from pathlib import Path

from evo_harness.graph import GraphState
from evo_harness.graph_eval import (
    GraphEvalCase,
    GraphRunResult,
    markdown_section,
    verify_graph_result,
)


def make_case(tmp_path: Path, **overrides) -> GraphEvalCase:
    material = tmp_path / "material.md"
    material.write_text("细胞膜 控制物质进出。细胞核 含遗传物质。约分 很重要。", encoding="utf-8")
    values = {
        "case_id": "edu-metric-case",
        "graph_id": "edu.explain-concept.graph",
        "inputs": {},
        "material_path": "material.md",
        "min_chars": 1,
        "grounded_terms": ["细胞膜", "约分"],
        "required_terms": ["细胞核"],
        "forbidden_terms": ["减数分裂"],
        "tags": {"domain": "biology"},
    }
    values.update(overrides)
    return GraphEvalCase(**values)


def make_result(tmp_path: Path, text: str) -> GraphRunResult:
    return GraphRunResult(
        run_id="run-1",
        graph_id="edu.explain-concept.graph",
        status="completed",
        final_output={"text": text},
        state=GraphState(outputs={"writer": {"text": text}}),
        executed_nodes=["writer"],
        trace_path=str(tmp_path / "missing.jsonl"),
        checkpoint_dir=str(tmp_path / "checkpoint"),
    )


def test_markdown_section_scopes_to_section_body():
    text = "## 题目\n1. q1\n2. q2\n## 答案\n1. a1\n2. a2\n"
    section = markdown_section(text, "题目")
    assert section.count("1.") == 1
    assert section.count("2.") == 1
    assert "a1" not in section
    assert "a2" not in section


def test_verify_education_grounding_terms_and_forbidden_terms(tmp_path: Path):
    case = make_case(tmp_path)
    result = make_result(
        tmp_path,
        "细胞膜控制物质进出，细胞核含遗传物质，约分时不改变大小。",
    )
    checks = verify_graph_result(case, result, tmp_path, 1.0)
    names = {check.name for check in checks}
    assert {"grounded_terms", "required_terms", "forbidden_terms"} <= names
    assert all(check.passed for check in checks)


def test_verify_reports_missing_grounding_and_forbidden_terms(tmp_path: Path):
    case = make_case(tmp_path)
    result = make_result(
        tmp_path,
        "细胞膜控制物质进出，细胞核含遗传物质，减数分裂不属于材料。",
    )
    checks = verify_graph_result(case, result, tmp_path, 1.0)
    failed = {check.name: check for check in checks if not check.passed}
    assert "grounded_terms" in failed
    assert "约分" in failed["grounded_terms"].details
    assert "forbidden_terms" in failed
