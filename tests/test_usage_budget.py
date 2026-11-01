import asyncio
import json
from pathlib import Path

from evo_harness.context import ContextManager
from evo_harness.events import JsonlEventStore
from evo_harness.executor import ToolExecutor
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
