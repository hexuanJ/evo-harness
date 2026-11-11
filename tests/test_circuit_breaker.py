import asyncio
from pathlib import Path

from evo_harness.executor import ToolCircuitBreaker, ToolExecutor
from evo_harness.policy import default_policy
from evo_harness.tools import Tool, ToolRegistry, ToolResult


def failing_registry() -> ToolRegistry:
    registry = ToolRegistry()

    async def handler(args, policy):
        return ToolResult(False, None, "permanent dependency failure")

    registry.register(
        Tool(
            name="fail",
            description="Always fail",
            parameters={"type": "object", "properties": {}},
            handler=handler,
        )
    )
    return registry


def test_circuit_breaker_opens_after_threshold():
    breaker = ToolCircuitBreaker(failure_threshold=3, cooldown_seconds=60)
    assert breaker.can_execute("tool")
    assert breaker.record_failure("tool") == "closed"
    assert breaker.record_failure("tool") == "closed"
    assert breaker.record_failure("tool") == "open"
    assert breaker.can_execute("tool") is False


def test_executor_trips_and_blocks_repeated_failures():
    async def scenario():
        breaker = ToolCircuitBreaker(failure_threshold=2, cooldown_seconds=60)
        executor = ToolExecutor(failing_registry(), circuit_breaker=breaker)
        policy = default_policy(Path("./workspace"))

        first = await executor.execute("fail", {}, policy)
        second = await executor.execute("fail", {}, policy)
        third = await executor.execute("fail", {}, policy)

        assert first.result.ok is False
        assert second.circuit_state == "open"
        assert second.circuit_open is True
        assert third.circuit_open is True
        assert "tool circuit is open" in third.result.error

    asyncio.run(scenario())


def test_executor_ablation_bypasses_schema_validation():
    async def scenario():
        registry = failing_registry()
        calls = []

        async def handler(args, policy):
            calls.append(args)
            return ToolResult(True, {"seen": args})

        registry.tools["fail"].handler = handler
        executor = ToolExecutor(
            registry,
            enable_schema_validation=False,
            enable_retry=False,
            enable_timeout=False,
            enable_content_guard=False,
            enable_circuit_breaker=False,
        )
        result = await executor.execute(
            "fail",
            {"unexpected": "value"},
            default_policy(Path("./workspace")),
        )
        assert result.result.ok is True
        assert result.validation_passed is True
        assert calls == [{"unexpected": "value"}]
        assert set(result.ablations) == {
            "schema_validation",
            "timeout",
            "retry",
            "content_guard",
            "circuit_breaker",
        }

    asyncio.run(scenario())
