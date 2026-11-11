"""Model Context Protocol bridge.

MCP standardizes how an external tool server is discovered and called.  This
bridge deliberately does **not** become a second execution path: MCP tools are
converted into the same ``Tool`` contract and therefore pass through JSON
Schema validation, approval, timeout, retry, redaction, content guard and
JSONL trace in ``ToolExecutor``.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .tools import Tool, ToolRegistry, ToolResult


MCP_PROTOCOL_VERSION = "2025-06-18"


@dataclass
class MCPServerConfig:
    name: str
    command: list[str]
    env: dict[str, str] = field(default_factory=dict)
    cwd: str | None = None
    request_timeout_seconds: float = 10.0
    startup_timeout_seconds: float = 10.0
    tool_timeout_seconds: float = 30.0
    approval_required: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MCPConfig:
    servers: list[MCPServerConfig] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "servers": [server.to_dict() for server in self.servers],
        }


class MCPError(RuntimeError):
    pass


def load_mcp_config(path: str | Path) -> MCPConfig:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if raw.get("version") != 1:
        raise MCPError("mcp config version must be 1")
    servers: list[MCPServerConfig] = []
    seen: set[str] = set()
    for item in raw.get("servers", []):
        name = str(item.get("name", "")).strip()
        command = [str(part) for part in item.get("command", [])]
        if not name or not command:
            raise MCPError("each MCP server requires name and command")
        normalized = re.sub(r"[^a-zA-Z0-9_.-]+", "-", name).strip("-")
        if not normalized or normalized in seen:
            raise MCPError(f"invalid or duplicate MCP server name: {name!r}")
        seen.add(normalized)
        servers.append(
            MCPServerConfig(
                name=normalized,
                command=command,
                env={
                    str(key): str(value)
                    for key, value in item.get("env", {}).items()
                },
                cwd=(
                    str(item["cwd"])
                    if item.get("cwd") is not None
                    else None
                ),
                request_timeout_seconds=max(
                    0.1, float(item.get("request_timeout_seconds", 10.0))
                ),
                startup_timeout_seconds=max(
                    0.1, float(item.get("startup_timeout_seconds", 10.0))
                ),
                tool_timeout_seconds=max(
                    0.1, float(item.get("tool_timeout_seconds", 30.0))
                ),
                approval_required=bool(item.get("approval_required", True)),
            )
        )
    return MCPConfig(servers=servers)


def mcp_tool_name(server_name: str, tool_name: str) -> str:
    safe_tool = re.sub(r"[^a-zA-Z0-9_.-]+", "-", tool_name).strip("-")
    if not safe_tool:
        raise MCPError(f"MCP tool has invalid name: {tool_name!r}")
    candidate = f"mcp__{server_name}__{safe_tool}"
    if len(candidate) > 64:
        suffix = hashlib.sha256(candidate.encode("utf-8")).hexdigest()[:8]
        candidate = f"{candidate[:55]}_{suffix}"
    return candidate


def mcp_content_to_tool_result(result: dict[str, Any]) -> ToolResult:
    is_error = bool(result.get("isError", False))
    content = result.get("content", [])
    normalized_content = list(content) if isinstance(content, list) else []
    text_parts: list[str] = []
    for item in normalized_content:
        if isinstance(item, dict) and item.get("type") == "text":
            text_parts.append(str(item.get("text", "")))
    return ToolResult(
        ok=not is_error,
        data={
            "mcp": True,
            "content": normalized_content,
            "text": "\n".join(part for part in text_parts if part),
            "structured_content": result.get("structuredContent"),
            "is_error": is_error,
        },
        error="MCP tool reported isError" if is_error else None,
    )


class MCPStdioClient:
    """A small newline-delimited JSON-RPC client for one MCP stdio server."""

    def __init__(self, config: MCPServerConfig):
        self.config = config
        self.process: asyncio.subprocess.Process | None = None
        self._next_id = 0
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._notifications: list[dict[str, Any]] = []
        self._reader_task: asyncio.Task[None] | None = None
        self._initialized = False

    async def start(self) -> None:
        if self.process is not None:
            return
        self.process = await asyncio.create_subprocess_exec(
            *self.config.command,
            cwd=self.config.cwd,
            env=self.config.env or None,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        self._reader_task = asyncio.create_task(self._read_loop())

    async def _read_loop(self) -> None:
        assert self.process is not None and self.process.stdout is not None
        while True:
            line = await self.process.stdout.readline()
            if not line:
                break
            try:
                message = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if not isinstance(message, dict):
                continue
            message_id = message.get("id")
            if isinstance(message_id, int) and message_id in self._pending:
                future = self._pending.pop(message_id)
                if not future.done():
                    if message.get("error"):
                        future.set_exception(
                            MCPError(
                                f"MCP error {message['error'].get('code')}: "
                                f"{message['error'].get('message')}"
                            )
                        )
                    else:
                        future.set_result(message.get("result") or {})
            elif message.get("method"):
                self._notifications.append(message)

    async def _send(self, payload: dict[str, Any]) -> None:
        assert self.process is not None and self.process.stdin is not None
        self.process.stdin.write(
            (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode(
                "utf-8"
            )
        )
        await self.process.stdin.drain()

    async def _request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        if self.process is None:
            raise MCPError("MCP client has not started")
        self._next_id += 1
        request_id = self._next_id
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": method,
        }
        if params is not None:
            payload["params"] = params
        await self._send(payload)
        try:
            return await asyncio.wait_for(
                future,
                timeout=timeout or self.config.request_timeout_seconds,
            )
        except asyncio.TimeoutError as exc:
            self._pending.pop(request_id, None)
            raise MCPError(f"MCP request timed out: {method}") from exc

    async def initialize(self) -> dict[str, Any]:
        if self._initialized:
            return {}
        started = time.monotonic()
        result = await asyncio.wait_for(
            self._request(
                "initialize",
                {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "evo-harness", "version": "0.22.0"},
                },
                timeout=self.config.startup_timeout_seconds,
            ),
            timeout=self.config.startup_timeout_seconds,
        )
        await self._send(
            {
                "jsonrpc": "2.0",
                "method": "notifications/initialized",
            }
        )
        self._initialized = True
        return {"elapsed_seconds": time.monotonic() - started, **result}

    async def list_tools(self) -> list[dict[str, Any]]:
        await self.initialize()
        result = await self._request("tools/list")
        tools = result.get("tools", [])
        return tools if isinstance(tools, list) else []

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
    ) -> ToolResult:
        await self.initialize()
        result = await self._request(
            "tools/call",
            {"name": name, "arguments": arguments},
            timeout=self.config.tool_timeout_seconds,
        )
        return mcp_content_to_tool_result(result)

    async def aclose(self) -> None:
        if self._reader_task is not None:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except asyncio.CancelledError:
                pass
            self._reader_task = None
        if self.process is not None:
            if self.process.stdin is not None:
                self.process.stdin.close()
                try:
                    await self.process.stdin.wait_closed()
                except Exception:
                    pass
            try:
                self.process.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(self.process.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                self.process.kill()
                await self.process.wait()
        for future in self._pending.values():
            if not future.done():
                future.set_exception(MCPError("MCP client closed"))
        self._pending.clear()
        self.process = None
        self._initialized = False


class MCPToolBridge:
    """Discover MCP servers and project their tools into the harness registry."""

    def __init__(self, config: MCPConfig):
        self.config = config
        self.clients: dict[str, MCPStdioClient] = {}
        self.discovered: dict[str, list[dict[str, Any]]] = {}

    async def start(self) -> None:
        for server in self.config.servers:
            client = MCPStdioClient(server)
            await client.start()
            try:
                await client.initialize()
                self.clients[server.name] = client
            except Exception:
                await client.aclose()
                raise

    async def discover(self) -> dict[str, list[dict[str, Any]]]:
        if not self.clients:
            await self.start()
        self.discovered = {}
        for name, client in self.clients.items():
            self.discovered[name] = await client.list_tools()
        return self.discovered

    async def register_into(
        self,
        registry: ToolRegistry,
        *,
        server_names: list[str] | None = None,
    ) -> list[str]:
        discovered = await self.discover()
        selected = set(server_names or self.clients.keys())
        registered: list[str] = []
        for server_name in self.config.servers:
            if server_name.name not in selected:
                continue
            client = self.clients[server_name.name]
            for tool in discovered.get(server_name.name, []):
                remote_name = str(tool.get("name", ""))
                local_name = mcp_tool_name(server_name.name, remote_name)
                parameters = tool.get("inputSchema", {})
                if not isinstance(parameters, dict):
                    parameters = {"type": "object", "properties": {}}

                async def handler(
                    args: dict[str, Any],
                    policy: Any,
                    *,
                    _client: MCPStdioClient = client,
                    _remote_name: str = remote_name,
                ) -> ToolResult:
                    return await _client.call_tool(_remote_name, args)

                registry.register(
                    Tool(
                        name=local_name,
                        description=str(tool.get("description", "MCP tool")),
                        parameters=parameters,
                        handler=handler,
                        timeout_seconds=max(
                            0.1,
                            server_name.tool_timeout_seconds + 2.0,
                        ),
                        max_attempts=1,
                        danger_level="external",
                        # MCP is an arbitrary execution boundary.  Explicit
                        # approval is mandatory; config cannot disable this.
                        approval_required=True,
                        side_effect_level="external_unverifiable",
                        idempotent=False,
                    )
                )
                registered.append(local_name)
        return registered

    async def aclose(self) -> None:
        for client in self.clients.values():
            await client.aclose()
        self.clients.clear()

    async def __aenter__(self) -> "MCPToolBridge":
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.aclose()
