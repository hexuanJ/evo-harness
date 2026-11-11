"""Unified, auditable execution boundary for all tools."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from pathlib import Path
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

VOLATILE_ARGUMENT_KEYS = {"timestamp", "request_id", "nonce", "random"}

SIDE_EFFECT_LEVELS = {
    "read_only",
    "idempotent_write",
    "verifiable_write",
    "irreversible",
    "external_unverifiable",
}


def canonical_tool_args(args: dict[str, Any]) -> str:
    """Stable serialization for keys/signatures; excludes declared volatile fields."""

    def clean(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: clean(child)
                for key, child in sorted(value.items())
                if key.lower() not in VOLATILE_ARGUMENT_KEYS
            }
        if isinstance(value, list):
            return [clean(item) for item in value]
        return value

    return json.dumps(clean(args), ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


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
    outcome: str = "failed"
    idempotency_key: str | None = None
    replayed: bool = False
    repeated_count: int = 1
    loop_warning: bool = False
    loop_detected: bool = False
    side_effect_level: str = "read_only"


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


class ToolEffectStore:
    """Append-only record of attempted side effects, keyed for safe replays."""

    def __init__(self, root: str | Path):
        self.root = Path(root)

    @property
    def path(self) -> Path:
        return self.root / "tool_effects.jsonl"

    def lookup(self, idempotency_key: str) -> dict[str, Any] | None:
        if not self.path.exists():
            return None
        for line in reversed(self.path.read_text(encoding="utf-8").splitlines()):
            if not line.strip():
                continue
            value = json.loads(line)
            if value.get("idempotency_key") == idempotency_key:
                return value
        return None

    def record(self, value: dict[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(value, ensure_ascii=False, default=str) + "\n")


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
        effect_store: ToolEffectStore | None = None,
        repeated_call_limit: int = 3,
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
        self.effect_store = effect_store
        self.repeated_call_limit = max(2, repeated_call_limit)
        self._call_counts: dict[tuple[str, str], int] = {}
        self._loop_warnings: set[tuple[str, str]] = set()

    async def execute(
        self,
        name: str,
        args: dict[str, Any],
        policy: Policy,
        *,
        execution_context: dict[str, Any] | None = None,
    ) -> ToolExecutionResult:
        started = time.monotonic()
        context = dict(execution_context or {})
        run_id = str(context.get("run_id", "unscoped"))
        idempotency_key = str(
            context.get("idempotency_key")
            or (
                f"{run_id}:{name}:"
                + sha256_text(canonical_tool_args(args))
            )
        )
        call_signature = f"{run_id}:{name}:{sha256_text(canonical_tool_args(args))}"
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
                outcome="failed",
                idempotency_key=idempotency_key,
                side_effect_level="read_only",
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
                    outcome="failed",
                    idempotency_key=idempotency_key,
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
                outcome="failed",
                idempotency_key=idempotency_key,
                side_effect_level="read_only",
            )

        repeated_count = self._call_counts.get((run_id, call_signature), 0) + 1
        self._call_counts[(run_id, call_signature)] = repeated_count
        loop_warning = repeated_count >= self.repeated_call_limit - 1
        loop_detected = repeated_count >= self.repeated_call_limit
        if loop_detected:
            return ToolExecutionResult(
                result=ToolResult(
                    False,
                    {
                        "repeated_count": repeated_count,
                        "tool": name,
                        "signature": call_signature,
                    },
                    "loop detected: same tool and normalized arguments repeated",
                ),
                duration_seconds=time.monotonic() - started,
                loop_warning=True,
                loop_detected=True,
                repeated_count=repeated_count,
                idempotency_key=idempotency_key,
                circuit_state=circuit_state,
                ablations=ablations,
                outcome="failed",
                side_effect_level="read_only",
            )

        if self.effect_store is not None:
            historical = self.effect_store.lookup(idempotency_key)
            if historical is not None and historical.get("outcome") in {"ok", "in_doubt"}:
                historical_result = historical.get("result", {})
                replayed = ToolResult(
                    bool(historical_result.get("ok", False)),
                    historical_result.get("data"),
                    historical_result.get("error"),
                    outcome=str(historical_result.get("outcome", "ok")),
                )
                return ToolExecutionResult(
                    result=ToolResult(
                        replayed.ok,
                        {
                            **(replayed.data if isinstance(replayed.data, dict) else {}),
                            "idempotent_replay": True,
                        },
                        replayed.error,
                        outcome=replayed.outcome,
                    ),
                    duration_seconds=time.monotonic() - started,
                    idempotency_key=idempotency_key,
                    replayed=True,
                    repeated_count=repeated_count,
                    loop_warning=loop_warning,
                    circuit_state=circuit_state,
                    ablations=ablations,
                    outcome=replayed.outcome,
                    side_effect_level=str(tool.side_effect_level),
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
                    outcome="failed",
                    idempotency_key=idempotency_key,
                    side_effect_level=str(tool.side_effect_level),
                )

        timeout = float(getattr(tool, "timeout_seconds", self.default_timeout))
        max_attempts = max(1, int(getattr(tool, "max_attempts", 1)))
        if not self.enable_retry:
            max_attempts = 1
        retry_on = tuple(getattr(tool, "retry_on", ()) or ())
        retry_on_result_failure = bool(getattr(tool, "retry_on_result_failure", False))
        side_effect_level = str(
            tool.side_effect_level if tool.side_effect_level in SIDE_EFFECT_LEVELS else "external_unverifiable"
        )
        retryable_side_effect = side_effect_level in {"read_only", "idempotent_write"}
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
                    {
                        "status": "in_doubt" if not retryable_side_effect else "failed",
                        "side_effect_level": side_effect_level,
                    },
                    f"tool timed out after {timeout} seconds",
                )
                if retryable_side_effect and attempts < max_attempts:
                    continue
                break
            except retry_on as exc:
                if attempts >= max_attempts:
                    last_result = ToolResult(False, None, redact_error(str(exc)))
                continue
            except Exception as exc:
                last_result = ToolResult(
                    False,
                    (
                        {"status": "in_doubt", "side_effect_level": side_effect_level}
                        if side_effect_level in {"verifiable_write", "irreversible", "external_unverifiable"}
                        else None
                    ),
                    redact_error(str(exc)),
                )
                if side_effect_level in {"verifiable_write", "irreversible", "external_unverifiable"}:
                    outcome = "in_doubt"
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
        outcome = "ok" if last_result.ok else "in_doubt" if bool(
            isinstance(last_result.data, dict) and last_result.data.get("status") == "in_doubt"
        ) else "failed"
        if self.effect_store is not None and outcome in {"ok", "in_doubt"} and not loop_detected:
            self.effect_store.record(
                {
                    "idempotency_key": idempotency_key,
                    "run_id": run_id,
                    "tool": name,
                    "args_hash": call_signature,
                    "side_effect_level": side_effect_level,
                    "outcome": outcome,
                    "result": {
                        "ok": last_result.ok,
                        "data": last_result.data,
                        "error": last_result.error,
                        "outcome": outcome,
                    },
                    "recorded_at": time.time(),
                }
            )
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
            outcome=outcome,
            idempotency_key=idempotency_key,
            side_effect_level=side_effect_level,
            repeated_count=repeated_count,
            loop_warning=loop_warning,
            loop_detected=loop_detected,
        )
