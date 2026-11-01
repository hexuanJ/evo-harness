import asyncio
import json
from pathlib import Path

from evo_harness.events import JsonlEventStore
from evo_harness.graph import (
    END,
    GraphCheckpointStore,
    GraphDefinition,
    GraphNode,
    GraphRunner,
    GraphState,
    extract_json_object,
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
