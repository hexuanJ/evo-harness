"""Deterministic context management for tool-heavy agent runs."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass
class CompactionResult:
    messages: list[dict[str, Any]]
    compacted: bool
    before_messages: int
    after_messages: int
    before_chars: int
    after_chars: int
    strategy: str = "truncate_old_tool_observations"


def message_chars(messages: list[dict[str, Any]]) -> int:
    return len(json.dumps(messages, ensure_ascii=False, default=str))


class ContextManager:
    """Keep message contracts valid while shrinking old observations.

    This first version does not call another model to summarize.  LLM
    summarization can change semantics and hides cost; deterministic truncation
    is auditable and cheap.  It preserves every message so OpenAI-compatible
    assistant ``tool_calls`` remain paired with their ``tool`` responses.
    """

    def __init__(
        self,
        max_chars: int = 80_000,
        recent_messages_to_preserve: int = 8,
        observation_char_limit: int = 1_500,
    ):
        self.max_chars = max_chars
        self.recent_messages_to_preserve = recent_messages_to_preserve
        self.observation_char_limit = observation_char_limit

    @staticmethod
    def _observation_limit(message: dict[str, Any], limit: int) -> int:
        try:
            payload = json.loads(message.get("content", ""))
        except Exception:
            return limit
        # Successful payloads can be cut harder than useful error messages.
        if isinstance(payload, dict) and payload.get("ok") is False:
            return min(len(str(message.get("content", ""))), max(limit, 4_000))
        return limit

    def compact(self, messages: list[dict[str, Any]]) -> CompactionResult:
        before_chars = message_chars(messages)
        if before_chars <= self.max_chars:
            return CompactionResult(
                messages=messages,
                compacted=False,
                before_messages=len(messages),
                after_messages=len(messages),
                before_chars=before_chars,
                after_chars=before_chars,
            )

        compacted: list[dict[str, Any]] = []
        preserve_from = max(
            2,
            len(messages) - self.recent_messages_to_preserve,
        )
        for index, message in enumerate(messages):
            clone = dict(message)
            role = message.get("role")
            is_old = index >= 2 and index < preserve_from
            content = message.get("content")

            if is_old and role == "tool" and isinstance(content, str):
                limit = self._observation_limit(message, self.observation_char_limit)
                if len(content) > limit:
                    suffix = "...[truncated by EvoHarness ContextManager]"
                    keep = max(0, limit - len(suffix))
                    clone["content"] = content[:keep] + suffix
            # Very old assistant prose is also bounded, but tool_calls are never
            # modified because they are required for message pairing.
            if is_old and role == "assistant" and isinstance(content, str):
                if len(content) > self.observation_char_limit * 2:
                    suffix = "...[truncated by EvoHarness ContextManager]"
                    keep = max(
                        0,
                        self.observation_char_limit * 2 - len(suffix),
                    )
                    clone["content"] = content[:keep] + suffix
            compacted.append(clone)

        after_chars = message_chars(compacted)
        # If oversized observations remain in the preserved tail, shrink them
        # too.  This is rare but prevents repeated 100% over-budget requests.
        if after_chars > self.max_chars:
            tool_indices = [
                index
                for index, message in enumerate(compacted)
                if message.get("role") == "tool"
            ]
            # The newest two tool observations are the working scratchpad.
            # Older tail observations are compacted before the latest state.
            oversized = tool_indices[:-2]
            for index, message in enumerate(compacted):
                if index not in oversized:
                    continue
                content = message.get("content")
                if isinstance(content, str) and len(content) > self.observation_char_limit:
                    suffix = "...[truncated by EvoHarness ContextManager]"
                    keep = max(
                        0,
                        self.observation_char_limit - len(suffix),
                    )
                    compacted[index] = {
                        **message,
                        "content": content[:keep] + suffix,
                    }
                    after_chars = message_chars(compacted)
                    if after_chars <= self.max_chars:
                        break
            after_chars = message_chars(compacted)

        return CompactionResult(
            messages=compacted,
            compacted=True,
            before_messages=len(messages),
            after_messages=len(compacted),
            before_chars=before_chars,
            after_chars=after_chars,
        )
