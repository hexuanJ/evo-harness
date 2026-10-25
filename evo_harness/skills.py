from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class SkillValidationError(ValueError):
    """Raised when a skill manifest or its inputs are invalid."""


@dataclass(frozen=True)
class Skill:
    id: str
    version: str
    name: str
    description: str
    scenario: str
    instructions: str
    task_template: str
    input_schema: dict[str, Any]
    required_tools: list[str]
    source_path: Path

    def validate_inputs(self, inputs: dict[str, Any]) -> None:
        if not isinstance(inputs, dict):
            raise SkillValidationError("skill inputs must be a dict")

        schema = self.input_schema
        properties = schema.get("properties", {})
        required = schema.get("required", [])

        for key in required:
            if key not in inputs or inputs[key] in (None, ""):
                raise SkillValidationError(f"missing required input: {key}")

        unknown = set(inputs) - set(properties)
        if unknown:
            raise SkillValidationError(f"unknown inputs: {', '.join(sorted(unknown))}")

        for key, value in inputs.items():
            expected = properties.get(key, {}).get("type")

            if expected == "string" and not isinstance(value, str):
                raise SkillValidationError(f"input {key} must be a string")
            if expected == "integer" and (isinstance(value, bool) or not isinstance(value, int)):
                raise SkillValidationError(f"input {key} must be an integer")
            if expected == "number" and (isinstance(value, bool) or not isinstance(value, (int, float))):
                raise SkillValidationError(f"input {key} must be a number")
            if expected == "boolean" and not isinstance(value, bool):
                raise SkillValidationError(f"input {key} must be a boolean")

            if expected in {"integer", "number"} and not isinstance(value, bool):
                minimum = properties.get(key, {}).get("minimum")
                maximum = properties.get(key, {}).get("maximum")
                if minimum is not None and value < minimum:
                    raise SkillValidationError(f"input {key} must be >= {minimum}")
                if maximum is not None and value > maximum:
                    raise SkillValidationError(f"input {key} must be <= {maximum}")

            if expected == "string":
                min_length = properties.get(key, {}).get("minLength")
                max_length = properties.get(key, {}).get("maxLength")
                if min_length is not None and len(value) < min_length:
                    raise SkillValidationError(
                        f"input {key} must have at least {min_length} characters"
                    )
                if max_length is not None and len(value) > max_length:
                    raise SkillValidationError(
                        f"input {key} must have at most {max_length} characters"
                    )

            enum = properties.get(key, {}).get("enum")
            if enum and value not in enum:
                raise SkillValidationError(
                    f"input {key} must be one of: {', '.join(map(str, enum))}"
                )

    def render_task(self, inputs: dict[str, Any]) -> str:
        self.validate_inputs(inputs)

        values: dict[str, Any] = {}
        for key, prop in self.input_schema.get("properties", {}).items():
            values[key] = prop.get("default", "")
        values.update(inputs)

        try:
            return self.task_template.format(**values)
        except KeyError as exc:
            raise SkillValidationError(f"task template references missing input: {exc.args[0]}") from exc


class SkillRegistry:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self._skills: dict[str, Skill] = {}
        self.discover()

    def discover(self) -> None:
        self._skills.clear()

        if not self.root.exists():
            return

        for manifest_path in sorted(self.root.rglob("skill.json")):
            skill = self._load(manifest_path)
            if skill.id in self._skills:
                raise SkillValidationError(
                    f"duplicate skill id {skill.id}: "
                    f"{self._skills[skill.id].source_path} and {skill.source_path}"
                )
            self._skills[skill.id] = skill

    def _load(self, manifest_path: Path) -> Skill:
        try:
            raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise SkillValidationError(f"invalid skill JSON: {manifest_path}: {exc}") from exc

        required_fields = [
            "id",
            "version",
            "name",
            "description",
            "scenario",
            "instructions",
            "task_template",
            "input_schema",
        ]
        missing = [field_name for field_name in required_fields if not raw.get(field_name)]
        if missing:
            raise SkillValidationError(
                f"skill manifest {manifest_path} is missing fields: {', '.join(missing)}"
            )

        if not isinstance(raw["input_schema"], dict):
            raise SkillValidationError(f"input_schema must be an object: {manifest_path}")

        required_tools = raw.get("required_tools", [])
        if not isinstance(required_tools, list) or not all(isinstance(x, str) for x in required_tools):
            raise SkillValidationError(f"required_tools must be a list of strings: {manifest_path}")

        return Skill(
            id=raw["id"],
            version=str(raw["version"]),
            name=raw["name"],
            description=raw["description"],
            scenario=raw["scenario"],
            instructions=raw["instructions"],
            task_template=raw["task_template"],
            input_schema=raw["input_schema"],
            required_tools=required_tools,
            source_path=manifest_path.resolve(),
        )

    def list(self) -> list[Skill]:
        return sorted(self._skills.values(), key=lambda skill: (skill.scenario, skill.id))

    def get(self, skill_id: str) -> Skill:
        try:
            return self._skills[skill_id]
        except KeyError as exc:
            available = ", ".join(skill.id for skill in self.list()) or "<none>"
            raise KeyError(f"skill not found: {skill_id}; available: {available}") from exc
