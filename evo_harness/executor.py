"""Unified, auditable execution boundary for all tools."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

from .approvals import (
    ApprovalDecision,
    ApprovalProvider,
    DenyByDefaultApprovalProvider,
    ToolApprovalRequest,
)
from .guard import ContentGuard, GuardedToolResult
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
    approval_required: bool = False
    approval_decision: ApprovalDecision | None = None
    untrusted_wrapped: bool = False
    injection_flags: list[dict[str, str]] = field(default_factory=list)
    circuit_open: bool = False
    circuit_state: str = "closed"
    ablations: list[str] = field(default_factory=list)


@dataclass
class ToolCircuitBreaker:
    """Stop repeated calls to one failing tool before a session melts down."""

    failure_threshold: int = 3
    cooldown_seconds: float = 60.0
    failures: dict[str, int] = field(default_factory=dict)
    opened_at: dict[str, float] = field(default_factory=dict)

    def state(self, tool: str, *, now: float | None = None) -> str:
        now = time.monotonic() if now is None else now
        opened = self.opened_at.get(tool)
        if opened is None:
            return "closed"
        if self.cooldown_seconds > 0 and now - opened >= self.cooldown_seconds:
            self.opened_at.pop(tool, None)
            self.failures[tool] = 0
            return "half_open"
        return "open"

    def can_execute(self, tool: str) -> bool:
        return self.state(tool) != "open"

    def record_success(self, tool: str) -> None:
        self.failures[tool] = 0
        self.opened_at.pop(tool, None)

    def record_failure(self, tool: str) -> str:
        if self.state(tool) == "half_open":
            self.failures[tool] = self.failure_threshold
        else:
            self.failures[tool] = self.failures.get(tool, 0) + 1
        if self.failures[tool] >= self.failure_threshold:
            self.opened_at[tool] = time.monotonic()
            return "open"
        return "closed"


class ToolExecutor:
    """Execute one tool with schema validation, timeout, retry and audit data."""

    def __init__(
        self,
        registry: ToolRegistry,
        default_timeout: float = 30.0,
        approval_provider: ApprovalProvider | None = None,
        content_guard: ContentGuard | None = None,
        circuit_breaker: ToolCircuitBreaker | None = None,
        *,
        enable_schema_validation: bool = True,
        enable_timeout: bool = True,
        enable_retry: bool = True,
        enable_content_guard: bool = True,
        enable_circuit_breaker: bool = True,
    ):
        self.registry = registry
        self.default_timeout = default_timeout
        self.approval_provider = approval_provider
        self.content_guard = content_guard or ContentGuard()
        self.circuit_breaker = circuit_breaker or ToolCircuitBreaker()
        self.enable_schema_validation = enable_schema_validation
        self.enable_timeout = enable_timeout
        self.enable_retry = enable_retry
        self.enable_content_guard = enable_content_guard
        self.enable_circuit_breaker = enable_circuit_breaker

    async def execute(
        self,
        name: str,
        args: dict[str, Any],
        policy: Policy,
    ) -> ToolExecutionResult:
        started = time.monotonic()
        ablations: list[str] = []
        if not self.enable_schema_validation:
            ablations.append("schema_validation")
        if not self.enable_timeout:
            ablations.append("timeout")
        if not self.enable_retry:
            ablations.append("retry")
        if not self.enable_content_guard:
            ablations.append("content_guard")
        try:
            tool = self.registry.get(name)
        except KeyError as exc:
            return ToolExecutionResult(
                result=ToolResult(False, None, str(exc)),
                duration_seconds=time.monotonic() - started,
                validation_passed=False,
                validation_errors=[f"tool {name} is not registered"],
                circuit_state="disabled" if not self.enable_circuit_breaker else "closed",
                ablations=ablations,
            )

        circuit_open = False
        if self.enable_circuit_breaker:
            circuit_state = self.circuit_breaker.state(name)
            if circuit_state == "open":
                return ToolExecutionResult(
                    result=ToolResult(
                        False,
                        None,
                        f"tool circuit is open after repeated failures: {name}",
                    ),
                    duration_seconds=time.monotonic() - started,
                    circuit_open=True,
                    circuit_state=circuit_state,
                    ablations=ablations,
                )
        else:
            circuit_state = "disabled"
            ablations.append("circuit_breaker")

        try:
            if self.enable_schema_validation:
                validate_schema(args, tool.parameters)
        except SchemaValidationError as exc:
            return ToolExecutionResult(
                result=ToolResult(False, None, f"tool arguments rejected: {exc}"),
                duration_seconds=time.monotonic() - started,
                validation_passed=False,
                validation_errors=[str(exc)],
                circuit_state=circuit_state,
                ablations=ablations,
            )

        approval_required = bool(tool.approval_required) or (
            tool.danger_level in policy.require_approval_for
        )
        decision: ApprovalDecision | None = None
        if approval_required:
            request = ToolApprovalRequest(
                tool=name,
                danger_level=tool.danger_level,
                args=redact_value(args),
                policy_reason=(
                    "tool explicitly requires approval"
                    if tool.approval_required
                    else f"policy requires approval for {tool.danger_level} tools"
                ),
            )
            provider = self.approval_provider or DenyByDefaultApprovalProvider()
            decision = await provider.approve(request)
            if not decision.approved:
                return ToolExecutionResult(
                    result=ToolResult(
                        False,
                        None,
                        f"tool approval denied: {decision.reason}",
                    ),
                    duration_seconds=time.monotonic() - started,
                    validation_passed=True,
                    approval_required=True,
                    approval_decision=decision,
                    circuit_state=circuit_state,
                    ablations=ablations,
                )

        timeout = float(getattr(tool, "timeout_seconds", self.default_timeout))
        max_attempts = max(1, int(getattr(tool, "max_attempts", 1)))
        if not self.enable_retry:
            max_attempts = 1
        retry_on = tuple(getattr(tool, "retry_on", ()) or ())
        retry_on_result_failure = bool(getattr(tool, "retry_on_result_failure", False))
        attempts = 0
        last_result: ToolResult | None = None
        timed_out = False

        while attempts < max_attempts:
            attempts += 1
            try:
                if self.enable_timeout:
                    last_result = await asyncio.wait_for(
                        tool.handler(args, policy),
                        timeout=timeout,
                    )
                else:
                    last_result = await tool.handler(args, policy)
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
        if self.enable_content_guard:
            guarded = self.content_guard.guard(name, last_result)
            last_result = guarded.result
            untrusted_wrapped = guarded.untrusted_wrapped
            injection_flags = guarded.injection_flags
        else:
            untrusted_wrapped = False
            injection_flags = []
        if last_result.ok:
            self.circuit_breaker.record_success(name)
        else:
            circuit_state = self.circuit_breaker.record_failure(name)
            circuit_open = circuit_state == "open"
        return ToolExecutionResult(
            result=last_result,
            attempts=attempts,
            duration_seconds=time.monotonic() - started,
            validation_passed=True,
            timed_out=timed_out,
            approval_required=approval_required,
            approval_decision=decision,
            untrusted_wrapped=untrusted_wrapped,
            injection_flags=injection_flags,
            circuit_open=circuit_open,
            circuit_state=circuit_state,
            ablations=list(dict.fromkeys(ablations)),
        )
