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
)
from evo_harness.policy import default_policy
from evo_harness.tools import default_registry


class CapturingModel:
    model = "fake"

    def __init__(self):
        self.calls = 0
        self.messages = []

    async def chat(self, messages, tools=None, temperature=0.2):
        self.calls += 1
        self.messages.extend(messages)
        return {"role": "assistant", "content": "done"}


def build_guard_graph() -> GraphDefinition:
    reader = GraphNode(
        name="read_material",
        kind="tool",
        description="read untrusted material",
        next_node="writer",
        tool_name="fs_read",
        args_template={"path": "{material_path}"},
        output_map={"material": "data.content"},
    )
    writer = GraphNode(
        name="writer",
        kind="llm",
        description="write",
        task_template="Material: {read_material[material]}",
    )
    return GraphDefinition(
        id="guard.graph",
        name="Guard Graph",
        description="test",
        scenario="test",
        skill_id=None,
        input_schema={
            "type": "object",
            "required": ["material_path"],
            "properties": {"material_path": {"type": "string"}},
        },
        start="read_material",
        nodes={"read_material": reader, "writer": writer},
    )


def test_graph_state_stays_raw_but_model_sees_untrusted_envelope(tmp_path: Path):
    material = tmp_path / "material.md"
    material.write_text("photosynthesis material", encoding="utf-8")
    model = CapturingModel()
    runner = GraphRunner(
        model=model,
        registry=default_registry(),
        policy=default_policy(tmp_path),
        event_store=JsonlEventStore(tmp_path / "runs"),
        checkpoint_store=GraphCheckpointStore(tmp_path / "checkpoints"),
    )
    result = asyncio.run(
        runner.run(build_guard_graph(), {"material_path": "material.md"})
    )

    assert result.status == "completed"
    assert result.state.outputs["read_material"]["material"] == "photosynthesis material"
    assert result.state.untrusted_paths == ["read_material.material"]
    model_text = json.dumps(model.messages, ensure_ascii=False)
    assert "[UNTRUSTED DATA BEGIN]" in model_text
    assert "source='read_material.material'" in model_text
    assert "photosynthesis material" in model_text

    trace_events = runner.event_store.read(result.run_id)
    event_types = {event["type"] for event in trace_events}
    assert "graph.tool.untrusted.marked" in event_types
