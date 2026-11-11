"""Information-loss evaluation for deterministic context compaction."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any


PATH_PATTERN = re.compile(r"(?:[\w.\-]+/)+[\w.\-]+")
NUMBER_PATTERN = re.compile(r"(?<![\w])(?:\d+\.\d+|\d+%|\d+)(?![\w])")
QUOTED_PATTERN = re.compile(r"[\"'「『]([^\"'」』]{2,80})[\"'」』]")


def message_chars(messages: list[dict[str, Any]]) -> int:
    return len(json.dumps(messages, ensure_ascii=False, default=str))


def extract_critical_entities(
    messages: list[dict[str, Any]],
    *,
    required_entities: list[str] | None = None,
) -> list[str]:
    text = "\n".join(
        str(message.get("content", ""))
        for message in messages
        if message.get("role") == "tool"
    )
    entities = set(PATH_PATTERN.findall(text))
    entities.update(NUMBER_PATTERN.findall(text))
    entities.update(match.group(1) for match in QUOTED_PATTERN.finditer(text))
    if required_entities:
        entities.update(item for item in required_entities if item)
    return sorted(entities, key=lambda item: (-len(item), item))


@dataclass
class CompactionFidelity:
    before_chars: int
    after_chars: int
    critical_entity_count: int
    retained_entity_count: int
    critical_info_retention_rate: float
    lost_entities: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_compaction(
    *,
    before: list[dict[str, Any]],
    after: list[dict[str, Any]],
    required_entities: list[str] | None = None,
) -> CompactionFidelity:
    entities = extract_critical_entities(before, required_entities=required_entities)
    after_text = json.dumps(after, ensure_ascii=False, default=str)
    lost = [item for item in entities if item not in after_text]
    retained = len(entities) - len(lost)
    return CompactionFidelity(
        before_chars=message_chars(before),
        after_chars=message_chars(after),
        critical_entity_count=len(entities),
        retained_entity_count=retained,
        critical_info_retention_rate=round(retained / len(entities), 6) if entities else 1.0,
        lost_entities=lost,
    )
