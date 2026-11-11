from __future__ import annotations

import json
import re
import string
from dataclasses import asdict, dataclass, field
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

import httpx

from .policy import Policy


@dataclass
class ToolResult:
    ok: bool
    data: Any
    error: str | None = None
    outcome: str = "ok"

    def __post_init__(self) -> None:
        if self.outcome == "ok" and not self.ok:
            self.outcome = "failed"


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[[dict[str, Any], Policy], Awaitable[ToolResult]]
    timeout_seconds: float = 30.0
    max_attempts: int = 1
    retry_on: tuple[type[BaseException], ...] = ()
    retry_on_result_failure: bool = False
    danger_level: str = "normal"
    approval_required: bool = False
    side_effect_level: str = "read_only"
    idempotent: bool = True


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

    def scoped(self, allowed_tools: list[str]) -> "ToolRegistry":
        """Create a registry containing only explicitly allowed tools."""

        unknown = [name for name in allowed_tools if name not in self.tools]
        if unknown:
            raise ValueError(f"unknown tools in scoped registry: {', '.join(unknown)}")

        scoped_registry = ToolRegistry()
        for name in allowed_tools:
            scoped_registry.register(self.tools[name])
        return scoped_registry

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


def _query_tokens(value: str) -> set[str]:
    text = value.lower()
    text = "".join(ch for ch in text if ch not in set(string.punctuation))
    stopwords = {
        "a", "an", "the", "of", "in", "on", "at", "to", "and", "or",
        "which", "what", "who", "whom", "whose", "was", "were", "is",
        "are", "did", "do", "does", "have", "has", "had", "for", "with",
    }
    return {token for token in text.split() if token and token not in stopwords}


async def select_evidence(args: dict[str, Any], policy: Policy) -> ToolResult:
    """Select relevant JSON contexts without placing the whole file in context."""

    try:
        path = policy.check_read(args["path"])
        query = str(args.get("query", ""))
        top_k = max(1, min(int(args.get("top_k", 4)), 10))
        payload = json.loads(path.read_text(encoding="utf-8"))
        contexts = payload.get("candidate_contexts", [])
        query_tokens = _query_tokens(query)

        scored: list[dict[str, Any]] = []
        for index, context in enumerate(contexts):
            title = str(context.get("title", ""))
            text = str(context.get("text", ""))
            title_tokens = _query_tokens(title)
            text_tokens = _query_tokens(text)
            title_overlap = len(query_tokens & title_tokens)
            text_overlap = len(query_tokens & text_tokens)
            score = 2.0 * title_overlap + text_overlap
            scored.append(
                {
                    "index": index,
                    "title": title,
                    "text": text,
                    "score": score,
                }
            )

        selected = sorted(scored, key=lambda item: (-item["score"], item["index"]))[:top_k]
        return ToolResult(
            True,
            {
                "path": str(path),
                "query_tokens": sorted(query_tokens),
                "selected": selected,
            },
        )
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
                "additionalProperties": False,
            },
            handler=fs_read,
            timeout_seconds=30.0,
            max_attempts=2,
            retry_on=(OSError,),
            side_effect_level="read_only",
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
                "additionalProperties": False,
            },
            handler=fs_write,
            timeout_seconds=30.0,
            max_attempts=1,
            danger_level="dangerous",
            side_effect_level="idempotent_write",
            idempotent=True,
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
                "additionalProperties": False,
            },
            handler=list_workspace,
            timeout_seconds=30.0,
            max_attempts=2,
            retry_on=(OSError,),
            side_effect_level="read_only",
        )
    )

    registry.register(
        Tool(
            name="select_evidence",
            description=(
                "Select the most relevant contexts from a benchmark-style JSON file. "
                "Use this before reading a large contexts.json file."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "query": {"type": "string"},
                    "top_k": {"type": "integer", "minimum": 1, "maximum": 10},
                },
                "required": ["path", "query"],
                "additionalProperties": False,
            },
            handler=select_evidence,
            timeout_seconds=30.0,
            max_attempts=2,
            retry_on=(OSError, json.JSONDecodeError),
            side_effect_level="read_only",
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
                    "timeout": {"type": "number", "minimum": 1, "maximum": 60},
                },
                "required": ["url"],
                "additionalProperties": False,
            },
            handler=http_get,
            timeout_seconds=20.0,
            max_attempts=2,
            retry_on=(httpx.TransportError,),
            danger_level="network",
            side_effect_level="read_only",
        )
    )

    # Import lazily: rag.py imports the shared Tool/Policy contracts above.
    from .rag import register_rag_tools

    register_rag_tools(registry)

    return registry
