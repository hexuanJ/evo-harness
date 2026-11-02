from pathlib import Path

import pytest

from evo_harness.graph import GraphDefinition, GraphNode


def test_model_role_is_restricted_to_llm_nodes():
    with pytest.raises(ValueError, match="non-llm node"):
        GraphDefinition(
            id="bad.graph",
            name="Bad Graph",
            description="test",
            scenario="test",
            skill_id=None,
            input_schema={"type": "object"},
            start="tool",
            nodes={
                "tool": GraphNode(
                    name="tool",
                    kind="tool",
                    description="tool",
                    tool_name="list_workspace",
                    model_role="writer",
                )
            },
        ).validate()
