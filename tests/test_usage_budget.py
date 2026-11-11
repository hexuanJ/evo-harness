import asyncio
import json
from pathlib import Path

from evo_harness.context import ContextManager
from evo_harness.costs import CostCalculator, ModelPrice
from evo_harness.events import JsonlEventStore
from evo_harness.executor import ToolExecutor
from evo_harness.graph import (
    END,
    GraphCheckpointStore,
    GraphDefinition,
    GraphNode,
    GraphRunner,
)
from evo_harness.loop import AgentLoop
from evo_harness.policy import default_policy
from evo_harness.tools import ToolRegistry


class UsageModel:
    model = "fake-usage-model"
    last_usage = {
        "prompt_tokens": 20,
        "completion_tokens": 10,
        "total_tokens": 30,
    }

    def __init__(self):
        self.calls = 0

    async def chat(self, messages, tools=None, temperature=0.2):
        self.calls += 1
        return {"role": "assistant", "content": "done"}


def test_agent_loop_records_usage(tmp_path: Path):
    model = UsageModel()
    loop = AgentLoop(
        model=model,
        registry=ToolRegistry(),
        policy=default_policy(tmp_path),
        event_store=JsonlEventStore(tmp_path / "runs"),
    )
    result = asyncio.run(loop.run("task"))

    assert model.calls == 1
    assert result.total_usage == {
        "prompt_tokens": 20,
        "completion_tokens": 10,
        "total_tokens": 30,
        "model_request_count": 1,
    }
    usage_events = [
        event for event in result.events if event["type"] == "model.usage"
    ]
    assert usage_events[0]["data"]["total_tokens"] == 30


def test_agent_loop_aggregates_configured_cost(tmp_path: Path):
    model = UsageModel()
    calculator = CostCalculator(
        {
            "fake-usage-model": ModelPrice(
                input_per_million=1_000,
                output_per_million=2_000,
                currency="CNY",
            )
        }
    )
    loop = AgentLoop(
        model=model,
        registry=ToolRegistry(),
        policy=default_policy(tmp_path),
        event_store=JsonlEventStore(tmp_path / "runs"),
        cost_calculator=calculator,
    )
    result = asyncio.run(loop.run("task"))

    assert result.total_cost["amount"] == 0.04
    assert result.total_cost["currency"] == "CNY"
    assert result.total_cost["pricing_known"] is True


def test_agent_loop_stops_before_model_when_budget_exhausted(tmp_path: Path):
    policy = default_policy(tmp_path)
    policy.max_total_tokens = 0
    model = UsageModel()
    loop = AgentLoop(
        model=model,
        registry=ToolRegistry(),
        policy=policy,
        event_store=JsonlEventStore(tmp_path / "runs"),
    )
    result = asyncio.run(loop.run("task"))

    assert model.calls == 0
    assert result.final_message == "已达到 token 预算上限，运行被停止。"
    assert result.events[-1]["type"] == "run.stopped.token_budget"


def test_agent_loop_allows_final_response_at_budget_limit(tmp_path: Path):
    policy = default_policy(tmp_path)
    policy.max_total_tokens = 30
    model = UsageModel()
    loop = AgentLoop(
        model=model,
        registry=ToolRegistry(),
        policy=policy,
        event_store=JsonlEventStore(tmp_path / "runs"),
    )
    result = asyncio.run(loop.run("task"))

    assert model.calls == 1
    assert result.final_message == "done"
    assert not any(
        event["type"] == "run.stopped.token_budget" for event in result.events
    )


def test_graph_runner_aggregates_usage_across_llm_nodes(tmp_path: Path):
    graph = GraphDefinition(
        id="usage.graph",
        name="Usage Graph",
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
            ),
            "writer": GraphNode(
                name="writer",
                kind="llm",
                description="write",
                next_node=END,
                task_template="write",
            ),
        },
    )
    calculator = CostCalculator(
        {
            "fake-usage-model": ModelPrice(
                input_per_million=1_000,
                output_per_million=2_000,
                currency="CNY",
            )
        }
    )
    runner = GraphRunner(
        model=UsageModel(),
        registry=ToolRegistry(),
        policy=default_policy(tmp_path),
        event_store=JsonlEventStore(tmp_path / "runs"),
        checkpoint_store=GraphCheckpointStore(tmp_path / "checkpoints"),
        cost_calculator=calculator,
    )
    result = asyncio.run(runner.run(graph, {}))

    assert result.status == "completed"
    assert result.total_usage["model_request_count"] == 2
    assert result.total_usage["total_tokens"] == 60
    assert result.total_cost["amount"] == 0.08
    assert result.total_cost["currency"] == "CNY"
    assert result.total_cost["pricing_known"] is True


def test_agent_loop_stops_after_cost_budget(tmp_path: Path):
    class ToolThenFinalModel:
        model = "fake-usage-model"

        def __init__(self):
            self.calls = 0

        async def chat(self, messages, tools=None, temperature=0.2):
            self.calls += 1
            self.last_usage = {
                "prompt_tokens": 10,
                "completion_tokens": 20,
                "total_tokens": 30,
            }
            if self.calls == 1:
                return {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call-1",
                            "function": {
                                "name": "fail",
                                "arguments": "{}",
                            },
                        }
                    ],
                }



def test_agent_loop_stops_after_cost_budget(tmp_path: Path):
    class ToolThenFinalModel:
        model = "fake-usage-model"

        def __init__(self):
            self.calls = 0

        async def chat(self, messages, tools=None, temperature=0.2):
            self.calls += 1
            self.last_usage = {
                "prompt_tokens": 10,
                "completion_tokens": 20,
                "total_tokens": 30,
            }
            if self.calls == 1:
                return {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call-1",
                            "function": {
                                "name": "fail",
                                "arguments": "{}",
                            },
                        }
                    ],
                }
            return {"role": "assistant", "content": "done"}

    calculator = CostCalculator(
        {
            "fake-usage-model": ModelPrice(
                input_per_million=1_000,
                output_per_million=2_000,
                currency="CNY",
            )
        }
    )
    policy = default_policy(tmp_path)
    policy.max_steps = 10
    policy.max_total_cost = 0.05
    policy.cost_currency = "CNY"
    loop = AgentLoop(
        model=ToolThenFinalModel(),
        registry=ToolRegistry(),
        policy=policy,
        event_store=JsonlEventStore(tmp_path / "runs"),
        cost_calculator=calculator,
    )
    result = asyncio.run(loop.run("task"))

    assert "已达到成本预算上限" in result.final_message
    assert any(
        event["type"] == "run.stopped.cost_budget"
        and event["data"].get("max_total_cost") == 0.05
        for event in result.events
    )
    assert result.total_cost["pricing_known"] is True
    assert result.total_cost["amount"] >= 0.05
