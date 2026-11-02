"""Pluggable human approval boundary for side-effectful tools."""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable


@dataclass(frozen=True)
class ToolApprovalRequest:
    """Redacted, auditable description of a side-effectful tool call."""

    tool: str
    danger_level: str
    args: dict[str, Any]
    policy_reason: str


@dataclass
class ApprovalDecision:
    approved: bool
    approver: str
    reason: str
    decision_id: str = field(default_factory=lambda: uuid.uuid4().hex)


class ApprovalProvider:
    """Base class so providers can be statically typed without extra deps."""

    async def approve(self, request: ToolApprovalRequest) -> ApprovalDecision:
        raise NotImplementedError


class DenyByDefaultApprovalProvider(ApprovalProvider):
    """Safe fallback when approval is required but no approver is configured."""

    async def approve(self, request: ToolApprovalRequest) -> ApprovalDecision:
        return ApprovalDecision(
            approved=False,
            approver="system",
            reason=(
                f"tool {request.tool} requires approval, but no approval "
                "provider is configured"
            ),
        )


class StaticApprovalProvider(ApprovalProvider):
    """Deterministic provider for tests, service accounts and explicit policies."""

    def __init__(
        self,
        approved_tools: set[str] | None = None,
        approver: str = "static-policy",
        reason: str = "approved by explicit static policy",
    ):
        self.approved_tools = approved_tools or set()
        self.approver = approver
        self.reason = reason

    async def approve(self, request: ToolApprovalRequest) -> ApprovalDecision:
        approved = request.tool in self.approved_tools
        return ApprovalDecision(
            approved=approved,
            approver=self.approver,
            reason=(
                self.reason
                if approved
                else f"tool {request.tool} is not in the static allowlist"
            ),
        )


class CallbackApprovalProvider(ApprovalProvider):
    """Adapter for sync/async business approval services or console prompts."""

    def __init__(
        self,
        callback: Callable[
            [ToolApprovalRequest], ApprovalDecision | Awaitable[ApprovalDecision]
        ],
        approver: str = "external-callback",
    ):
        self.callback = callback
        self.approver = approver

    async def approve(self, request: ToolApprovalRequest) -> ApprovalDecision:
        value = self.callback(request)
        if isinstance(value, ApprovalDecision):
            return value
        return await asyncio.shield(value)


class ConsoleApprovalProvider(ApprovalProvider):
    """Interactive provider for local CLI use; never use in unattended jobs."""

    def __init__(self, input_function=input):
        self.input_function = input_function

    async def approve(self, request: ToolApprovalRequest) -> ApprovalDecision:
        args_text = str(request.args)
        answer = await asyncio.to_thread(
            self.input_function,
            f"Approve {request.tool} [{request.danger_level}]? args={args_text} "
            "[yes/no]: ",
        )
        normalized = answer.strip().lower()
        approved = normalized in {"y", "yes", "approve"}
        return ApprovalDecision(
            approved=approved,
            approver="console-user",
            reason="user approved" if approved else "user rejected",
        )
