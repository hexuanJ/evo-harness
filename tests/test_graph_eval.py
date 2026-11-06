import json
from dataclasses import asdict
from pathlib import Path

from evo_harness.graph import GraphRunResult, GraphState
from evo_harness.graph_eval import (
    GraphEvalCase,
    GraphEvalRunner,
    list_graph_eval_cases,
    load_graph_eval_case,
    verify_graph_result,
)


def make_result(tmp_path: Path, status: str = "completed") -> GraphRunResult:
    output = tmp_path / "output" / "result.md"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("## 核心定义\n内容", encoding="utf-8")
    trace = tmp_path / "trace.jsonl"
    trace.parent.mkdir(parents=True, exist_ok=True)
    trace.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "type": "graph.tool.started",
                        "data": {
                            "node": "read_material",
                            "tool": "fs_read",
                            "args": {"path": "material.md"},
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "graph.tool.finished",
                        "data": {
                            "node": "read_material",
                            "tool": "fs_read",
                            "observation": {"ok": True},
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "graph.completed",
                        "data": {"duration_seconds": 0.1},
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return GraphRunResult(
        run_id="run-1",
        graph_id="test.graph",
        status=status,
        final_output={"text": "## 核心定义\n内容"},
        state=GraphState(
            inputs={"material_path": "material.md"},
            outputs={
                "read_material": {"material": "content"},
                "planner": {
                    "definition": "ok",
                    "key_points": ["a", "b", "c"],
                    "text": "## 核心定义\n内容",
                },
            },
        ),
        executed_nodes=["read_material", "planner"],
        trace_path=str(trace),
        checkpoint_dir=str(tmp_path / "checkpoint"),
    )


def make_case() -> GraphEvalCase:
    return GraphEvalCase(
        case_id="case-1",
        graph_id="test.graph",
        inputs={"material_path": "material.md"},
        expected_nodes=["read_material", "planner"],
        require_material_read=True,
        material_path="material.md",
        required_output_keys={"planner": ["definition", "key_points"]},
        required_list_lengths={"planner.key_points": 3},
        required_sections=["核心定义"],
        section_source_node="planner",
        expected_output_path="output/result.md",
        min_chars=3,
    )


def test_verify_passes_structured_graph_result(tmp_path: Path):
    checks = verify_graph_result(make_case(), make_result(tmp_path), tmp_path, 0.1)
    assert all(check.passed for check in checks)


def test_verify_fails_wrong_list_length_or_section(tmp_path: Path):
    result = make_result(tmp_path)
    result.state.outputs["planner"]["key_points"] = ["a"]

    checks = verify_graph_result(make_case(), result, tmp_path, 0.1)
    by_name = {check.name: check for check in checks}
    assert by_name["list_length:planner.key_points"].passed is False


def test_graph_eval_runner_creates_report(tmp_path: Path):
    class FakeGraphRunner:
        async def run(self, graph, inputs):
            return make_result(tmp_path / "run")

    fake_graph = type("FakeGraph", (), {"id": "test.graph"})()
    case = make_case()
    evals = tmp_path / "evals"
    evals.mkdir()
    output = tmp_path / "output" / "result.md"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("## 核心定义\n内容", encoding="utf-8")
    runner = GraphEvalRunner(
        graph_runner_builder=lambda workspace: FakeGraphRunner(),
        graph_provider=lambda graph_id: fake_graph,
        evals_dir=evals,
        reports_dir=tmp_path / "reports",
    )

    import asyncio

    report = asyncio.run(runner.run_case(case, tmp_path))
    assert report.passed is True
    assert (tmp_path / "reports" / f"{report.eval_id}.json").exists()
    assert (tmp_path / "reports" / f"{report.eval_id}.md").exists()


def test_load_and_filter_graph_eval_case(tmp_path: Path):
    path = tmp_path / "case.json"
    raw = {
        "case_id": "edu-graph-001",
        "graph_id": "edu.explain-concept.graph",
        "inputs": {"concept": "光合作用", "audience": "初中生"},
        "expected_nodes": ["read_material", "concept_planner", "education_writer"],
    }
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")

    case = load_graph_eval_case(path)
    assert case.case_id == "edu-graph-001"
    assert list_graph_eval_cases(tmp_path, "edu.explain-concept.graph") == [case]
    assert list_graph_eval_cases(tmp_path, "other.graph") == []


def test_graph_eval_runner_applies_offset_once(tmp_path: Path):
    class FakeGraphRunner:
        async def run(self, graph, inputs):
            return make_result(tmp_path / "run")

    fake_graph = type("FakeGraph", (), {"id": "test.graph"})()
    evals = tmp_path / "evals"
    evals.mkdir()
    output = tmp_path / "output" / "result.md"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("## 核心定义\n内容", encoding="utf-8")
    for index in range(2):
        case = make_case()
        case.case_id = f"case-{index}"
        (evals / f"case-{index}.json").write_text(
            json.dumps(asdict(case), ensure_ascii=False),
            encoding="utf-8",
        )
    runner = GraphEvalRunner(
        graph_runner_builder=lambda workspace: FakeGraphRunner(),
        graph_provider=lambda graph_id: fake_graph,
        evals_dir=evals,
        reports_dir=tmp_path / "reports",
    )

    import asyncio

    reports = asyncio.run(runner.run_graph("test.graph", tmp_path, offset=1))
    assert [report.case_id for report in reports] == ["case-1"]
