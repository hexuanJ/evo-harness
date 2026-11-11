import asyncio
import hashlib
import json
from pathlib import Path

from evo_harness.executor import (
    ToolCircuitBreaker,
    ToolEffectStore,
    ToolExecutor,
    canonical_tool_args,
)
from evo_harness.policy import default_policy
from evo_harness.tools import Tool, ToolRegistry, ToolResult


def tool(name: str, side_effect_level: str, *, calls=None, idempotent=True):
    async def handler(args, policy):
        if calls is not None:
            calls.append(args)
        if name in {"timeout", "external_timeout"}:
            await asyncio.sleep(10)
        return ToolResult(True, {"tool": name, **args}, outcome="ok")

    return Tool(
        name=name,
        description=name,
        parameters={"type": "object", "properties": {}},
        handler=handler,
        timeout_seconds=0.01,
        side_effect_level=side_effect_level,
        idempotent=idempotent,
    )


def registry():
    registry = ToolRegistry()
    registry.register(tool("read", "read_only"))
    registry.register(tool("timeout", "read_only"))
    registry.register(tool("external_timeout", "external_unverifiable", idempotent=False))
    registry.register(tool("idem", "idempotent_write"))
    registry.register(tool("external", "external_unverifiable", idempotent=False))
    return registry


def run(executor, name, args):
    return asyncio.run(
        executor.execute(
            name,
            args,
            default_policy(Path("./workspace")),
            execution_context={"run_id": "run-1", "step": 1, "call_id": "call-1"},
        )
    )


def test_timeout_for_external_tool_is_in_doubt_not_failed():
    executor = ToolExecutor(registry(), enable_circuit_breaker=False)
    result = run(executor, "external_timeout", {})
    assert result.timed_out is True
    assert result.outcome == "in_doubt"
    assert result.result.data["status"] == "in_doubt"


def test_timeout_for_read_only_tool_remains_failed_and_retryable():
    executor = ToolExecutor(registry(), enable_circuit_breaker=False)
    result = run(executor, "timeout", {})
    assert result.timed_out is True
    assert result.outcome == "failed"
    assert result.result.data["status"] == "failed"


def test_successful_idempotent_write_replay_does_not_execute_handler(tmp_path: Path):
    calls = []
    reg = ToolRegistry()
    reg.register(tool("idem", "idempotent_write", calls=calls))
    store = ToolEffectStore(tmp_path / "effects")
    executor = ToolExecutor(reg, effect_store=store, enable_circuit_breaker=False)
    policy = default_policy(Path("./workspace"))
    first = asyncio.run(
        executor.execute(
            "idem",
            {"path": "output/a.md", "content": "x"},
            policy,
            execution_context={"run_id": "run-1"},
        )
    )
    second = asyncio.run(
        executor.execute(
            "idem",
            {"path": "output/a.md", "content": "x"},
            policy,
            execution_context={"run_id": "run-1"},
        )
    )

    assert first.outcome == "ok"
    assert second.replayed is True
    assert second.outcome == "ok"
    assert len(calls) == 1
    assert (tmp_path / "effects" / "tool_effects.jsonl").exists()


def test_same_signature_warns_then_stops_successful_loop(tmp_path: Path):
    executor = ToolExecutor(registry(), repeated_call_limit=3)
    one = run(executor, "read", {"path": "same.md"})
    two = run(executor, "read", {"path": "same.md"})
    three = run(executor, "read", {"path": "same.md"})

    assert one.loop_warning is False
    assert two.loop_warning is True
    assert two.loop_detected is False
    assert three.loop_detected is True
    assert three.outcome == "failed"


def test_volatile_arguments_do_not_change_idempotency_key():
    args_a = {"path": "output/a.md", "timestamp": 1}
    args_b = {"path": "output/a.md", "timestamp": 2}
    key_a = hashlib.sha256(canonical_tool_args(args_a).encode()).hexdigest()
    key_b = hashlib.sha256(canonical_tool_args(args_b).encode()).hexdigest()
    assert key_a == key_b
