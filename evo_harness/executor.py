"""Unified, auditable execution boundary for all tools."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

from .policy import Policy
from .schema import SchemaValidationError, validate_schema
from .tools import ToolRegistry, ToolResult


SENSITIVE_KEY_MARKERS = {
    "api_key",
    "apikey",
    "authorization",
    "credential",
    "password",
    "secret",
    "token",
}


def redact_value(value: Any) -> Any:
    """Recursively redact known secret-bearing keys in tool arguments."""

    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for key, child in value.items():
            normalized = str(key).lower().replace("-", "_")
            if any(marker in normalized for marker in SENSITIVE_KEY_MARKERS):
                redacted[key] = "[REDACTED]"
            else:
                redacted[key] = redact_value(child)
        return redacted
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    return value


def redact_error(error: str | None) -> str | None:
    if not error:
        return error
    redacted = str(error)
    lowered = redacted.lower()
    for marker in ("bearer ", "sk-", "api_key="):
        position = lowered.find(marker.lower())
        if position == -1:
            continue
        tail = redacted[position + len(marker) :]
        end = len(tail)
        for separator in (" ", "\n", "&", "\"", "'"):
            found = tail.find(separator)
            if found != -1:
                end = min(end, found)
        redacted = redacted[: position + len(marker)] + "[REDACTED]" + tail[end:]
        lowered = redacted.lower()
    return redacted


@dataclass
class ToolExecutionResult:
    result: ToolResult
    attempts: int = 1
    duration_seconds: float = 0.0
    validation_passed: bool = True
    validation_errors: list[str] = field(default_factory=list)
    timed_out: bool = False


class ToolExecutor:
    """Execute one tool with schema validation, timeout, retry and audit data."""

    def __init__(self, registry: ToolRegistry, default_timeout: float = 30.0):
        self.registry = registry
        self.default_timeout = default_timeout

    async def execute(
        self,
        name: str,
        args: dict[str, Any],
        policy: Policy,
    ) -> ToolExecutionResult:
        started = time.monotonic()
        try:
            tool = self.registry.get(name)
        except KeyError as exc:
            return ToolExecutionResult(
                result=ToolResult(False, None, str(exc)),
                duration_seconds=time.monotonic() - started,
                validation_passed=False,
                validation_errors=[f"tool {name} is not registered"],
            )

        try:
            validate_schema(args, tool.parameters)
        except SchemaValidationError as exc:
            return ToolExecutionResult(
                result=ToolResult(False, None, f"tool arguments rejected: {exc}"),
                duration_seconds=time.monotonic() - started,
                validation_passed=False,
                validation_errors=[str(exc)],
            )

        timeout = float(getattr(tool, "timeout_seconds", self.default_timeout))
        max_attempts = max(1, int(getattr(tool, "max_attempts", 1)))
        retry_on = tuple(getattr(tool, "retry_on", ()) or ())
        retry_on_result_failure = bool(getattr(tool, "retry_on_result_failure", False))
        attempts = 0
        last_result: ToolResult | None = None
        timed_out = False

        while attempts < max_attempts:
            attempts += 1
            try:
                last_result = await asyncio.wait_for(
                    tool.handler(args, policy),
                    timeout=timeout,
                )
                if last_result.ok or not retry_on_result_failure:
                    break
            except asyncio.TimeoutError:
                timed_out = True
                last_result = ToolResult(
                    False,
                    None,
                    f"tool timed out after {timeout} seconds",
                )
                break
            except retry_on as exc:
                if attempts >= max_attempts:
                    last_result = ToolResult(False, None, redact_error(str(exc)))
                continue
            except Exception as exc:
                last_result = ToolResult(
                    False,
                    None,
                    redact_error(str(exc)),
                )
                break

        assert last_result is not None
        if last_result.error:
            last_result.error = redact_error(last_result.error)
        return ToolExecutionResult(
            result=last_result,
            attempts=attempts,
            duration_seconds=time.monotonic() - started,
            validation_passed=True,
            timed_out=timed_out,
        )
