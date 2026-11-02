import asyncio
from pathlib import Path

from evo_harness.approvals import StaticApprovalProvider, ToolApprovalRequest
from evo_harness.executor import ToolExecutor
from evo_harness.events import JsonlEventStore
from evo_harness.graph import (
    END,
    GraphCheckpointStore,
    GraphDefinition,
    GraphNode,
    GraphRunner,
)
from evo_harness.policy import Policy
from evo_harness.policy import default_policy
from evo_harness.tools import ToolRegistry as Registry
from evo_harness.tools import Tool, ToolRegistry, ToolResult


def build_write_registry(calls):
    async def handler(args, policy):
        calls.append(args)
        return ToolResult(True, {"written": True})

    registry = ToolRegistry()
    registry.register(
        Tool(
            name="fs_write",
            description="write",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
            handler=handler,
            danger_level="dangerous",
            approval_required=True,
        )
    )
    return registry


def test_approval_denied_by_default_before_handler(tmp_path: Path):
    calls = []
    policy = default_policy(tmp_path)
    policy.require_approval_for = {"dangerous"}
    execution = asyncio.run(
        ToolExecutor(build_write_registry(calls)).execute(
            "fs_write", {"path": "output/a.txt"}, policy
        )
    )

    assert calls == []
    assert execution.result.ok is False
    assert execution.approval_required is True
    assert execution.approval_decision is not None
    assert execution.approval_decision.approved is False
    assert "no approval provider" in execution.result.error


def test_static_approval_allows_matching_tool(tmp_path: Path):
    calls = []
    policy = default_policy(tmp_path)
    policy.require_approval_for = {"dangerous"}
    provider = StaticApprovalProvider(approved_tools={"fs_write"})
    execution = asyncio.run(
        ToolExecutor(build_write_registry(calls), approval_provider=provider).execute(
            "fs_write", {"path": "output/a.txt"}, policy
        )
    )

    assert calls == [{"path": "output/a.txt"}]
    assert execution.result.ok is True
    assert execution.approval_decision.approved is True
    assert execution.approval_decision.approver == "static-policy"


def test_tool_level_approval_request_contains_redacted_args(tmp_path: Path):
    captured = {}

    async def provider(request: ToolApprovalRequest):
        captured.update(
            {
                "tool": request.tool,
                "args": request.args,
                "danger": request.danger_level,
            }
        )
        from evo_harness.approvals import ApprovalDecision

        return ApprovalDecision(False, "test", "deny")

    from evo_harness.approvals import CallbackApprovalProvider

    calls = []
    policy = default_policy(tmp_path)
    execution = asyncio.run(
        ToolExecutor(
            build_write_registry(calls),
            approval_provider=CallbackApprovalProvider(provider),
        ).execute(
            "fs_write",
            {"path": "output/a.txt", "api_key": "secret"},
            policy,
        )
    )
    assert captured["tool"] == "fs_write"
    assert captured["args"]["api_key"] == "[REDACTED]"
    assert captured["danger"] == "dangerous"
    assert execution.result.ok is False


def test_graph_runner_honors_tool_approval_provider(tmp_path: Path):
    class FinalModel:
        model = "fake"

        async def chat(self, messages, tools=None, temperature=0.2):
            return {"role": "assistant", "content": "done"}

    async def handler(args, policy):
        path = policy.workspace_root / args["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("ok", encoding="utf-8")
        return ToolResult(True, {"path": str(policy.workspace_root / args["path"])})

    registry = Registry()
    registry.register(
        Tool(
            name="fs_write",
            description="write",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
            handler=handler,
            danger_level="dangerous",
        )
    )
    graph = GraphDefinition(
        id="approval.graph",
        name="Approval Graph",
        description="test",
        scenario="test",
        skill_id=None,
        input_schema={
            "type": "object",
            "required": ["output_path"],
            "properties": {"output_path": {"type": "string"}},
        },
        start="write",
        nodes={
            "write": GraphNode(
                name="write",
                kind="tool",
                description="write",
                next_node=END,
                tool_name="fs_write",
                args_template={"path": "{output_path}"},
                allow_output_write=True,
            )
        },
    )
    policy = default_policy(tmp_path)
    policy.require_approval_for = {"dangerous"}
    runner = GraphRunner(
        model=FinalModel(),
        registry=registry,
        policy=policy,
        event_store=JsonlEventStore(tmp_path / "runs"),
        checkpoint_store=GraphCheckpointStore(tmp_path / "checkpoints"),
        approval_provider=StaticApprovalProvider(approved_tools={"fs_write"}),
    )
    result = asyncio.run(runner.run(graph, {"output_path": "output/approved.txt"}))

    assert result.status == "completed", result.error
    assert (tmp_path / "output" / "approved.txt").exists()
    events = runner.event_store.read(result.run_id)
    assert "graph.tool.approval.approved" in {event["type"] for event in events}
