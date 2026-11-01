import asyncio
import time

from evo_harness.executor import ToolExecutionResult, ToolExecutor, redact_error, redact_value
from evo_harness.policy import default_policy
from evo_harness.tools import Tool, ToolRegistry, ToolResult


def test_redact_value_and_error():
    value = redact_value(
        {"api_key": "secret", "headers": {"Authorization": "Bearer x"}, "safe": 1}
    )
    assert value["api_key"] == "[REDACTED]"
    assert value["headers"]["Authorization"] == "[REDACTED]"
    assert redact_error("request failed sk-abc123") == "request failed sk-[REDACTED]"


def test_executor_rejects_invalid_schema_without_handler():
    called = False

    async def handler(args, policy):
        nonlocal called
        called = True
        return ToolResult(True, {"ok": True})

    registry = ToolRegistry()
    registry.register(
        Tool(
            name="strict",
            description="strict",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
                "additionalProperties": False,
            },
            handler=handler,
        )
    )
    execution = asyncio.run(
        ToolExecutor(registry).execute(
            "strict",
            {"bad": True},
            default_policy(__import__("pathlib").Path("/tmp")),
        )
    )

    assert called is False
    assert execution.result.ok is False
    assert execution.validation_passed is False
    assert "bad is not an allowed property" in execution.result.error


def test_executor_retries_exception_and_records_duration():
    calls = 0

    async def flaky(args, policy):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("temporary")
        return ToolResult(True, {"calls": calls})

    registry = ToolRegistry()
    registry.register(
        Tool(
            name="flaky",
            description="flaky",
            parameters={"type": "object"},
            handler=flaky,
            max_attempts=2,
            retry_on=(RuntimeError,),
        )
    )
    execution = asyncio.run(
        ToolExecutor(registry).execute("flaky", {}, default_policy(__import__("pathlib").Path("/tmp")))
    )

    assert calls == 2
    assert execution.attempts == 2
    assert execution.result.data == {"calls": 2}
    assert execution.duration_seconds >= 0


def test_executor_enforces_timeout():
    async def slow(args, policy):
        await asyncio.sleep(0.05)
        return ToolResult(True, None)

    registry = ToolRegistry()
    registry.register(
        Tool(
            name="slow",
            description="slow",
            parameters={"type": "object"},
            handler=slow,
            timeout_seconds=0.01,
        )
    )
    execution = asyncio.run(
        ToolExecutor(registry).execute("slow", {}, default_policy(__import__("pathlib").Path("/tmp")))
    )
    assert execution.timed_out is True
    assert "timed out" in execution.result.error
