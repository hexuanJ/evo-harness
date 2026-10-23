from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable

import httpx

from .policy import Policy


@dataclass
class ToolResult:
    ok: bool
    data: Any
    error: str | None = None


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[[dict[str, Any], Policy], Awaitable[ToolResult]]


class ToolRegistry:
    def __init__(self):
        self.tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self.tools:
            raise ValueError(f"Tool already registered: {tool.name}")
        self.tools[tool.name] = tool

    def get(self, name: str) -> Tool:
        if name not in self.tools:
            raise KeyError(f"Tool not found: {name}")
        return self.tools[name]

    def openai_schemas(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters,
                },
            }
            for tool in self.tools.values()
        ]


async def fs_read(args: dict[str, Any], policy: Policy) -> ToolResult:
    try:
        path = policy.check_read(args["path"])
        if not path.exists():
            return ToolResult(False, None, f"文件不存在: {path}")
        if path.is_dir():
            return ToolResult(False, None, f"目标是目录而非文件: {path}")
        text = path.read_text(encoding="utf-8", errors="replace")
        return ToolResult(True, {"path": str(path), "content": text})
    except Exception as exc:
        return ToolResult(False, None, str(exc))


async def fs_write(args: dict[str, Any], policy: Policy) -> ToolResult:
    try:
        path = policy.check_write(args["path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        content = args["content"]
        path.write_text(content, encoding="utf-8")
        return ToolResult(True, {"path": str(path), "bytes": len(content.encode("utf-8"))})
    except Exception as exc:
        return ToolResult(False, None, str(exc))


async def list_workspace(args: dict[str, Any], policy: Policy) -> ToolResult:
    try:
        base = policy.resolve_inside_workspace(args.get("path", "."))
        if not base.exists():
            return ToolResult(False, None, f"路径不存在: {base}")
        if not base.is_dir():
            return ToolResult(False, None, f"目标不是目录: {base}")
        items = []
        for item in sorted(base.iterdir()):
            items.append(
                {
                    "path": str(item.relative_to(policy.workspace_root)),
                    "type": "dir" if item.is_dir() else "file",
                }
            )
        return ToolResult(True, {"items": items})
    except Exception as exc:
        return ToolResult(False, None, str(exc))


async def http_get(args: dict[str, Any], policy: Policy) -> ToolResult:
    try:
        url = args["url"]
        policy.check_http(url)
        timeout = float(args.get("timeout", 20))
        async with httpx.AsyncClient(follow_redirects=True, timeout=timeout) as client:
            resp = await client.get(url)
            content_type = resp.headers.get("content-type", "")
            body = resp.text if "text/" in content_type or "json" in content_type else ""
            return ToolResult(
                True,
                {
                    "status": resp.status_code,
                    "url": str(resp.url),
                    "content_type": content_type,
                    "body": body[:20000],
                },
            )
    except Exception as exc:
        return ToolResult(False, None, str(exc))


def default_registry() -> ToolRegistry:
    registry = ToolRegistry()

    registry.register(
        Tool(
            name="fs_read",
            description="Read a UTF-8 text file inside the workspace.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative or workspace path"}
                },
                "required": ["path"],
            },
            handler=fs_read,
        )
    )

    registry.register(
        Tool(
            name="fs_write",
            description="Write a UTF-8 text file. By default only workspace/output is writable.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
            handler=fs_write,
        )
    )

    registry.register(
        Tool(
            name="list_workspace",
            description="List files and directories under a workspace path.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Defaults to workspace root"}
                },
            },
            handler=list_workspace,
        )
    )

    registry.register(
        Tool(
            name="http_get",
            description="Fetch an allowed HTTP/HTTPS URL. Domain allowlist is enforced.",
            parameters={
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "timeout": {"type": "number"},
                },
                "required": ["url"],
            },
            handler=http_get,
        )
    )

    return registry
