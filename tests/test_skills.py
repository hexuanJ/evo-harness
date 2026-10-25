import json
from pathlib import Path

import pytest

from evo_harness.skills import SkillRegistry, SkillValidationError


def write_skill(root: Path) -> None:
    manifest = {
        "id": "test.hello",
        "version": "1.0.0",
        "name": "Hello Skill",
        "description": "Test skill",
        "scenario": "test",
        "instructions": "Be brief.",
        "task_template": "Say hello to {name} in {language}.",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "language": {
                    "type": "string",
                    "enum": ["Chinese", "English"],
                },
                "age": {
                    "type": "integer",
                    "minimum": 1,
                },
            },
            "required": ["name", "language"],
        },
        "required_tools": [],
    }

    path = root / "test" / "hello" / "skill.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")


def test_registry_discovers_skill(tmp_path: Path):
    write_skill(tmp_path)
    registry = SkillRegistry(tmp_path)

    assert len(registry.list()) == 1
    skill = registry.get("test.hello")
    assert skill.id == "test.hello"
    assert skill.required_tools == []


def test_render_task_and_validate_inputs(tmp_path: Path):
    write_skill(tmp_path)
    skill = SkillRegistry(tmp_path).get("test.hello")

    rendered = skill.render_task({"name": "Alice", "language": "Chinese"})
    assert rendered == "Say hello to Alice in Chinese."


def test_missing_required_input_is_rejected(tmp_path: Path):
    write_skill(tmp_path)
    skill = SkillRegistry(tmp_path).get("test.hello")

    with pytest.raises(SkillValidationError, match="missing required input"):
        skill.render_task({"name": "Alice"})


def test_unknown_input_is_rejected(tmp_path: Path):
    write_skill(tmp_path)
    skill = SkillRegistry(tmp_path).get("test.hello")

    with pytest.raises(SkillValidationError, match="unknown inputs"):
        skill.render_task({"name": "Alice", "language": "Chinese", "oops": "1"})


def test_integer_range_is_rejected(tmp_path: Path):
    write_skill(tmp_path)
    skill = SkillRegistry(tmp_path).get("test.hello")

    with pytest.raises(SkillValidationError, match="must be >= 1"):
        skill.render_task(
            {
                "name": "Alice",
                "language": "Chinese",
                "age": 0,
            }
        )
