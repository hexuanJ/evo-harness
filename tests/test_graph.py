import asyncio
import json
from pathlib import Path

import pytest

from evo_harness.events import JsonlEventStore
from evo_harness.graph import (
    END,
    GraphCheckpointStore,
    GraphDefinition,
    GraphNode,
    GraphRunner,
    GraphState,
    extract_json_object,
    validate_against_schema,
)
from evo_harness.policy import default_policy
from evo_harness.tools import default_registry


class FakeModel:
    def __init__(self):
        self.calls = 0

    async def chat(self, messages, tools=None, temperature=0.2):
        self.calls += 1
        if self.calls == 1:
            content = json.dumps(
                {
                    "definition": "定义",
                    "analogy": "类比",
                    "key_points": ["a", "b", "c"],
                    "misconceptions": ["x", "y"],
                    "questions": ["q1", "q2", "q3"],
                },
                ensure_ascii=False,
            )
        else:
            content = "## 核心定义\n完成"
        return {"role": "assistant", "content": content}


class FlakyJsonModel:
    def __init__(self):
        self.calls = 0

    async def chat(self, messages, tools=None, temperature=0.2):
        self.calls += 1
        if self.calls == 1:
            return {"role": "assistant", "content": "not json"}
        if self.calls == 2:
            return {
                "role": "assistant",
                "content": json.dumps(
                    {
                        "definition": "定义",
                        "key_points": ["a", "b", "c"],
                    },
                    ensure_ascii=False,
                ),
            }
        return {"role": "assistant", "content": "## 核心定义\n完成"}


def build_graph() -> GraphDefinition:
    reader = GraphNode(
        name="read_material",
        kind="tool",
        description="read",
        next_node="plan",
        tool_name="fs_read",
        args_template={"path": "{material_path}"},
        output_map={"material": "data.content"},
    )
    plan = GraphNode(
        name="plan",
        kind="llm",
        description="plan",
        next_node="write",
        system_prompt="Return JSON.",
        task_template="Material: {read_material[material]}",
        structured_output=True,
        output_schema={
            "type": "object",
            "required": ["definition", "key_points"],
            "properties": {
                "definition": {"type": "string"},
                "key_points": {"type": "array"},
            },
        },
    )
    write = GraphNode(
        name="write",
        kind="llm",
        description="write",
        task_template="Write using {plan[definition]}",
    )
    return GraphDefinition(
        id="test.graph",
        name="Test Graph",
        description="test",
        scenario="test",
        skill_id=None,
        input_schema={
            "type": "object",
            "required": ["material_path"],
            "properties": {"material_path": {"type": "string"}},
        },
        start="read_material",
        nodes={"read_material": reader, "plan": plan, "write": write},
    )


def test_extract_json_object_supports_plain_and_fenced_json():
    assert extract_json_object('{"a": 1}') == {"a": 1}
    assert extract_json_object('```json\n{"a": 1}\n```') == {"a": 1}


def test_validate_against_schema_enforces_array_cardinality():
    schema = {
        "type": "object",
        "required": ["misconceptions"],
        "properties": {
            "misconceptions": {
                "type": "array",
                "minItems": 2,
                "maxItems": 2,
            },
        },
    }
    validate_against_schema(
        {"misconceptions": ["one", "two"]},
        schema,
        "planner",
    )
    with pytest.raises(ValueError, match="at least 2 items"):
        validate_against_schema({"misconceptions": ["one"]}, schema, "planner")
    with pytest.raises(ValueError, match="at most 2 items"):
        validate_against_schema(
            {"misconceptions": ["one", "two", "three"]},
            schema,
            "planner",
        )


def test_graph_runner_executes_tool_and_llm_nodes(tmp_path: Path):
    material = tmp_path / "material.md"
    material.write_text("photosynthesis material", encoding="utf-8")
    graph = build_graph()
    runner = GraphRunner(
        model=FakeModel(),
        registry=default_registry(),
        policy=default_policy(tmp_path),
        event_store=JsonlEventStore(tmp_path / "runs"),
        checkpoint_store=GraphCheckpointStore(tmp_path / "checkpoints"),
    )

    result = asyncio.run(
        runner.run(graph, {"material_path": "material.md"})
    )

    assert result.status == "completed"
    assert result.executed_nodes == ["read_material", "plan", "write"]
    assert result.final_output == {"text": "## 核心定义\n完成"}
    assert result.state.outputs["read_material"]["material"] == "photosynthesis material"
    assert result.state.outputs["plan"]["definition"] == "定义"
    checkpoint = json.loads(
        (Path(result.checkpoint_dir) / "latest.json").read_text(encoding="utf-8")
    )
    assert checkpoint["status"] == "completed"
    trace = (Path(result.trace_path)).read_text(encoding="utf-8").splitlines()
    event_types = {json.loads(line)["type"] for line in trace if line}
    assert "graph.started" in event_types
    assert "graph.agent.started" in event_types
    assert "run.started" not in event_types


def test_graph_runner_rejects_unknown_input(tmp_path: Path):
    runner = GraphRunner(
        model=FakeModel(),
        registry=default_registry(),
        policy=default_policy(tmp_path),
        event_store=JsonlEventStore(tmp_path / "runs"),
        checkpoint_store=GraphCheckpointStore(tmp_path / "checkpoints"),
    )
    result = asyncio.run(
        runner.run(build_graph(), {"material_path": "m.md", "bad": "x"})
    )
    assert result.status == "failed"
    assert "unknown graph inputs" in result.error


def test_graph_checkpoint_store_roundtrip(tmp_path: Path):
    store = GraphCheckpointStore(tmp_path / "checkpoints")
    state = GraphState(inputs={"a": 1}, outputs={"node": {"text": "ok"}})
    path = store.save("run-1", "graph-1", "running", "node", state)
    assert path.exists()
    assert store.read("run-1")["state"]["outputs"]["node"]["text"] == "ok"


def test_graph_failure_is_resumable_from_failed_node(tmp_path: Path):
    material = tmp_path / "material.md"
    material.write_text("photosynthesis material", encoding="utf-8")
    graph = build_graph()
    runner = GraphRunner(
        model=FlakyJsonModel(),
        registry=default_registry(),
        policy=default_policy(tmp_path),
        event_store=JsonlEventStore(tmp_path / "runs"),
        checkpoint_store=GraphCheckpointStore(tmp_path / "checkpoints"),
    )

    failed = asyncio.run(runner.run(graph, {"material_path": "material.md"}))
    assert failed.status == "failed"
    assert failed.failure_type == "llm_invalid_json"
    assert failed.executed_nodes == ["read_material", "plan"]

    checkpoint = runner.checkpoint_store.read(failed.run_id)
    assert checkpoint["status"] == "failed"
    assert checkpoint["active_node"] == "plan"
    assert checkpoint["executed_nodes"] == ["read_material"]
    assert "plan" not in checkpoint["state"]["outputs"]

    resumed = asyncio.run(runner.resume(graph, failed.run_id))
    assert resumed.status == "completed"
    assert resumed.resumed is True
    assert resumed.executed_nodes == ["read_material", "plan", "write"]
    assert resumed.final_output == {"text": "## 核心定义\n完成"}


def build_conditional_graph() -> GraphDefinition:
    reader = GraphNode(
        name="read_material",
        kind="tool",
        description="read",
        next_node="quality_check",
        tool_name="fs_read",
        args_template={"path": "{material_path}"},
        output_map={"material": "data.content"},
    )
    quality_check = GraphNode(
        name="quality_check",
        kind="verifier",
        description="route based on material length",
        next_node="END",
        route_output_path="status",
        routes={"pass": "END", "fail": "short_material_check"},
        checks=[
            {
                "name": "long_material",
                "path": "read_material.material",
                "op": "len_gte",
                "value": 20,
            }
        ],
    )
    short_material_check = GraphNode(
        name="short_material_check",
        kind="verifier",
        description="confirm repair branch ran",
        route_output_path="status",
        routes={"pass": "END"},
        checks=[
            {
                "name": "contains_material",
                "path": "read_material.material",
                "op": "contains",
                "value": "short",
            }
        ],
    )
    return GraphDefinition(
        id="conditional.graph",
        name="Conditional Graph",
        description="test",
        scenario="test",
        skill_id=None,
        input_schema={
            "type": "object",
            "required": ["material_path"],
            "properties": {"material_path": {"type": "string"}},
        },
        start="read_material",
        nodes={
            "read_material": reader,
            "quality_check": quality_check,
            "short_material_check": short_material_check,
        },
    )


def test_conditional_graph_routes_pass_and_fail(tmp_path: Path):
    runner = GraphRunner(
        model=FakeModel(),
        registry=default_registry(),
        policy=default_policy(tmp_path),
        event_store=JsonlEventStore(tmp_path / "runs"),
        checkpoint_store=GraphCheckpointStore(tmp_path / "checkpoints"),
    )
    graph = build_conditional_graph()

    long_material = tmp_path / "long.md"
    long_material.write_text("x" * 30, encoding="utf-8")
    passed = asyncio.run(runner.run(graph, {"material_path": "long.md"}))
    assert passed.status == "completed"
    assert passed.executed_nodes == ["read_material", "quality_check"]
    assert passed.final_output["status"] == "pass"

    short_material = tmp_path / "short.md"
    short_material.write_text("short", encoding="utf-8")
    failed = asyncio.run(runner.run(graph, {"material_path": "short.md"}))
    assert failed.status == "completed"
    assert failed.executed_nodes == [
        "read_material",
        "quality_check",
        "short_material_check",
    ]
    assert failed.final_output["status"] == "pass"


def test_graph_validation_rejects_unknown_route(tmp_path: Path):
    graph = build_conditional_graph()
    broken_node = graph.nodes["quality_check"]
    broken = GraphDefinition(
        **{
            **graph.__dict__,
            "nodes": {
                **graph.nodes,
                "quality_check": GraphNode(
                    **{
                        **broken_node.__dict__,
                        "routes": {"pass": "END", "fail": "missing"},
                    }
                ),
            },
        }
    )
    try:
        broken.validate()
    except Exception as exc:
        assert "routes to unknown nodes" in str(exc)
    else:
        raise AssertionError("expected GraphValidationError")
