import asyncio
import json
import sys
from pathlib import Path

import pytest

from evo_harness.approvals import ApprovalDecision, ApprovalProvider, ToolApprovalRequest
from evo_harness.executor import ToolExecutor
from evo_harness.mcp import (
    MCPError,
    MCPToolBridge,
    load_mcp_config,
    mcp_content_to_tool_result,
    mcp_tool_name,
)
from evo_harness.policy import default_policy
from evo_harness.tools import ToolRegistry


SERVER_SCRIPT = """import json
import sys

for raw in sys.stdin:
    request = json.loads(raw)
    method = request.get("method")
    request_id = request.get("id")
    if request_id is None:
        continue
    if method == "initialize":
        result = {"protocolVersion": "2025-06-18", "capabilities": {}}
    elif method == "tools/list":
        result = {
            "tools": [
                {
                    "name": "echo",
                    "description": "Echo input",
                    "inputSchema": {
                        "type": "object",
                        "required": ["text"],
                        "properties": {"text": {"type": "string"}},
                    },
                }
            ]
        }
    elif method == "tools/call":
        text = request["params"]["arguments"]["text"]
        result = {
            "content": [{"type": "text", "text": "echo:" + text}],
            "isError": False,
        }
    else:
        result = {}
    print(json.dumps({"jsonrpc": "2.0", "id": request_id, "result": result}), flush=True)
"""


class ApprovingProvider(ApprovalProvider):
    def __init__(self):
        self.requests = []

    async def approve(self, request: ToolApprovalRequest) -> ApprovalDecision:
        self.requests.append(request)
        return ApprovalDecision(True, "test approver", "approved by test")


def write_config(tmp_path: Path) -> Path:
    server = tmp_path / "mcp_server.py"
    server.write_text(SERVER_SCRIPT, encoding="utf-8")
    config = tmp_path / "mcp.json"
    config.write_text(
        json.dumps(
            {
                "version": 1,
                "servers": [
                    {
                        "name": "test",
                        "command": [sys.executable, str(server)],
                        "request_timeout_seconds": 2,
                        "startup_timeout_seconds": 2,
                        "tool_timeout_seconds": 2,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return config


def test_load_and_validate_mcp_config(tmp_path: Path):
    config = load_mcp_config(write_config(tmp_path))
    assert config.servers[0].name == "test"
    assert config.servers[0].approval_required is True
    with pytest.raises(MCPError):
        (tmp_path / "bad.json").write_text('{"version": 2, "servers": []}')
        load_mcp_config(tmp_path / "bad.json")


def test_mcp_content_conversion_and_namespacing():
    result = mcp_content_to_tool_result(
        {
            "content": [{"type": "text", "text": "ok"}],
            "structuredContent": {"answer": 2},
            "isError": False,
        }
    )
    assert result.ok is True
    assert result.data["text"] == "ok"
    assert result.data["structured_content"] == {"answer": 2}
    assert mcp_tool_name("test", "read file").startswith("mcp__test__read-file")


def test_mcp_stdio_bridge_discovery_and_tool_execution(tmp_path: Path):
    config_path = write_config(tmp_path)
    provider = ApprovingProvider()

    async def scenario():
        config = load_mcp_config(config_path)
        bridge = MCPToolBridge(config)
        await bridge.start()
        try:
            discovered = await bridge.discover()
            assert discovered["test"][0]["name"] == "echo"

            registry = ToolRegistry()
            registered = await bridge.register_into(registry)
            assert registered == ["mcp__test__echo"]

            policy = default_policy(tmp_path / "workspace")
            policy.require_approval_for.add("external")
            executor = ToolExecutor(registry, approval_provider=provider)
            executed = await executor.execute(
                "mcp__test__echo",
                {"text": "hello"},
                policy,
            )
            assert executed.result.ok is True
            assert executed.result.data["text"] == "echo:hello"
            assert executed.approval_required is True
            assert provider.requests[0].danger_level == "external"

            rejected = await executor.execute(
                "mcp__test__echo",
                {"wrong": "schema"},
                policy,
            )
            assert rejected.result.ok is False
            assert rejected.validation_passed is False
        finally:
            await bridge.aclose()

    asyncio.run(scenario())
