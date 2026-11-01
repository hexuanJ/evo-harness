from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

from .events import Event, JsonlEventStore
from .model import OpenAICompatibleModel
from .policy import Policy
from .skills import Skill
from .tools import ToolRegistry


SYSTEM_PROMPT = """You are EvoHarness, a careful agent operating inside a sandboxed workspace.

Rules:
1. Use tools for facts, files, and external data.
2. Do not fabricate file contents or web data.
3. Only write files under workspace/output unless explicitly allowed.
4. Before writing, make sure the requested output is clear.
5. Prefer concise, evidence-backed answers.
6. If a required action is impossible due to policy, explain the limitation.
"""


@dataclass
class AgentRunResult:
    run_id: str
    final_message: str
    tool_calls: list[dict[str, Any]]
    events: list[dict[str, Any]]


class AgentLoop:
    def __init__(
        self,
        model: OpenAICompatibleModel,
        registry: ToolRegistry,
        policy: Policy,
        event_store: JsonlEventStore,
        system_prompt: str | None = None,
        lifecycle_prefix: str = "run",
    ):
        self.model = model
        self.registry = registry
        self.policy = policy
        self.event_store = event_store
        self.system_prompt = system_prompt or SYSTEM_PROMPT
        self.lifecycle_prefix = lifecycle_prefix

    async def _emit(
        self,
        run_id: str,
        type_: str,
        data: dict[str, Any],
        parent_id: str | None = None,
    ) -> Event:
        event = Event(type=type_, run_id=run_id, data=data, parent_id=parent_id)
        return self.event_store.append(event)

    async def run(
        self,
        task: str,
        skill: Skill | None = None,
        run_id: str | None = None,
    ) -> AgentRunResult:
        run_id = run_id or uuid.uuid4().hex
        tool_call_records: list[dict[str, Any]] = []

        if skill is not None:
            missing_tools = [
                tool_name
                for tool_name in skill.required_tools
                if tool_name not in self.registry.tools
            ]
            if missing_tools:
                raise ValueError(
                    f"skill {skill.id} requires missing tools: {', '.join(missing_tools)}"
                )

        await self._emit(
            run_id,
            f"{self.lifecycle_prefix}.started",
            {
                "task": task,
                "workspace": str(self.policy.workspace_root),
                "max_steps": self.policy.max_steps,
                "skill": (
                    {
                        "id": skill.id,
                        "version": skill.version,
                        "scenario": skill.scenario,
                        "source": str(skill.source_path),
                    }
                    if skill is not None
                    else None
                ),
            },
        )

        system_content = self.system_prompt
        if skill is not None:
            system_content = (
                f"{SYSTEM_PROMPT}\n\n# Active Skill: {skill.id} v{skill.version}\n\n"
                f"{skill.instructions}"
            )

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_content},
            {
                "role": "user",
                "content": (
                    f"Workspace root: {self.policy.workspace_root}\n\n"
                    f"Task:\n{task}"
                ),
            },
        ]

        schemas = self.registry.openai_schemas()
        final_message = ""

        for step in range(self.policy.max_steps):
            req_event = await self._emit(
                run_id,
                "model.request.started",
                {"step": step, "messages": messages},
            )

            try:
                message = await self.model.chat(messages, tools=schemas)
            except Exception as exc:
                await self._emit(
                    run_id,
                    "model.request.failed",
                    {"step": step, "error": str(exc)},
                    parent_id=req_event.event_id,
                )
                raise

            await self._emit(
                run_id,
                "model.response.received",
                {"step": step, "message": message},
                parent_id=req_event.event_id,
            )

            messages.append(message)

            tool_calls = message.get("tool_calls") or []

            if not tool_calls:
                content = message.get("content") or ""
                if isinstance(content, list):
                    content = "\n".join(
                        item.get("text", "") for item in content if isinstance(item, dict)
                    )

                final_message = content
                await self._emit(
                    run_id,
                    f"{self.lifecycle_prefix}.completed",
                    {"step": step, "final_message": final_message},
                )
                break

            for tool_call in tool_calls:
                call_id = tool_call.get("id")
                function = tool_call.get("function", {})
                name = function.get("name")
                raw_args = function.get("arguments") or "{}"

                try:
                    args = json.loads(raw_args)
                except Exception:
                    args = {}

                record = {
                    "step": step,
                    "call_id": call_id,
                    "tool": name,
                    "args": args,
                }

                await self._emit(
                    run_id,
                    "tool.call.started",
                    record,
                    parent_id=req_event.event_id,
                )

                try:
                    tool = self.registry.get(name)
                    result = await tool.handler(args, self.policy)
                    observation = {
                        "ok": result.ok,
                        "data": result.data,
                        "error": result.error,
                    }
                except Exception as exc:
                    observation = {
                        "ok": False,
                        "data": None,
                        "error": str(exc),
                    }

                tool_call_records.append({**record, "observation": observation})

                await self._emit(
                    run_id,
                    "tool.call.finished",
                    {
                        "step": step,
                        "call_id": call_id,
                        "tool": name,
                        "observation": observation,
                    },
                    parent_id=req_event.event_id,
                )

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": json.dumps(observation, ensure_ascii=False, default=str),
                    }
                )

        if not final_message:
            final_message = "达到最大步数仍未产生最终结果。"
            await self._emit(
                run_id,
                f"{self.lifecycle_prefix}.stopped.max_steps",
                {"max_steps": self.policy.max_steps},
            )

        events = self.event_store.read(run_id)

        return AgentRunResult(
            run_id=run_id,
            final_message=final_message,
            tool_calls=tool_call_records,
            events=events,
        )
