import asyncio
import json
from pathlib import Path

import pytest

from evo_harness.config import (
    ConfigValidationError,
    load_cost_config,
    load_model_routing_config,
    parse_cost_config,
    parse_model_routing_config,
)
from evo_harness.costs import ModelPrice
from evo_harness.events import JsonlEventStore
from evo_harness.graph import (
    END,
    GraphCheckpointStore,
    GraphDefinition,
    GraphNode,
    GraphRunner,
)
from evo_harness.policy import default_policy
from evo_harness.router import ModelRouter
from evo_harness.tools import ToolRegistry


def test_parse_and_load_versioned_model_routing(tmp_path: Path):
    path = tmp_path / "routing.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "default": {"model": "cheap", "temperature": 0.1},
                "roles": {
                    "planner": {"model": "strong", "temperature": 0.0},
                    "writer": {"model": "balanced", "temperature": 0.2},
                },
            }
        ),
        encoding="utf-8",
    )
    config = load_model_routing_config(path)
    assert config.route_for(None) == ("default", config.default)
    assert config.route_for("planner")[1].model == "strong"

    with pytest.raises(ConfigValidationError, match="not configured"):
        config.route_for("verifier")


def test_model_routing_version_is_required():
    with pytest.raises(ConfigValidationError, match="version must be 1"):
        parse_model_routing_config({"default": {"model": "m"}})


def test_parse_cost_config_and_estimate():
    calculator = parse_cost_config(
        {
            "version": 1,
            "prices": {
                "flash": {
                    "input_per_million": 1000,
                    "output_per_million": 2000,
                    "currency": "cny",
                }
            },
        },
        source="config://prices",
    )
    cost = calculator.estimate(
        "flash",
        {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000},
    )
    assert cost["amount"] == 3000
    assert cost["currency"] == "CNY"
    assert cost["price_source"] == "config://prices"
    assert cost["cost_config_version"] == 1


def test_cost_loader_rejects_bad_version(tmp_path: Path):
    path = tmp_path / "prices.json"
    path.write_text(json.dumps({"version": 2, "prices": {}}), encoding="utf-8")
    with pytest.raises(ConfigValidationError, match="version must be 1"):
        load_cost_config(path)


class RoutedFakeModel:
    model = "base"
    temperature = 0.2

    def __init__(self):
        self.calls = {}

    def with_route(self, route):
        clone = object.__new__(type(self))
        clone.__dict__.update(self.__dict__)
        clone.model = route.model
        clone.temperature = route.temperature
        return clone

    async def chat(self, messages, tools=None, temperature=0.2):
        self.calls.setdefault(self.model, []).append(messages)
        return {"role": "assistant", "content": f"answer:{self.model}"}


def build_two_llm_graph() -> GraphDefinition:
    return GraphDefinition(
        id="routing.graph",
        name="Routing Graph",
        description="test",
        scenario="test",
        skill_id=None,
        input_schema={"type": "object"},
        start="planner",
        nodes={
            "planner": GraphNode(
                name="planner",
                kind="llm",
                description="plan",
                next_node="writer",
                task_template="plan",
                model_role="planner",
            ),
            "writer": GraphNode(
                name="writer",
                kind="llm",
                description="write",
                next_node=END,
                task_template="write",
                model_role="writer",
            ),
        },
    )


def test_graph_runner_routes_each_node_model(tmp_path: Path):
    base_model = RoutedFakeModel()
    router = ModelRouter(
        base_model,
        parse_model_routing_config(
            {
                "version": 1,
                "default": {"model": "base"},
                "roles": {
                    "planner": {"model": "planner-model", "temperature": 0},
                    "writer": {"model": "writer-model", "temperature": 0.2},
                },
            },
            source="config://routing",
        ),
    )
    runner = GraphRunner(
        model=base_model,
        registry=ToolRegistry(),
        policy=default_policy(tmp_path),
        event_store=JsonlEventStore(tmp_path / "runs"),
        checkpoint_store=GraphCheckpointStore(tmp_path / "checkpoints"),
        model_router=router,
    )
    result = asyncio.run(runner.run(build_two_llm_graph(), {}))

    assert result.status == "completed"
    assert result.node_models == {
        "planner": "planner-model",
        "writer": "writer-model",
    }
    assert set(base_model.calls) == {"planner-model", "writer-model"}
    trace = runner.event_store.read(result.run_id)
    routing_events = [
        event for event in trace if event["type"] == "graph.llm.started"
    ]
    assert routing_events[0]["data"]["routing_source"] == "config://routing"
