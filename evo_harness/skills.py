from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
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
    difficulty_variants: dict[str, str] = field(default_factory=dict)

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

    @staticmethod
    def difficulty_band(mastery: float) -> str:
        """Map BKT mastery [0,1] to a difficulty band name."""
        if mastery < 0.40:
            return "remedial"
        if mastery < 0.70:
            return "standard"
        return "advanced"

    def render_adaptive_task(
        self,
        inputs: dict[str, Any],
        *,
        learner_mastery: float,
    ) -> str:
        """Render task template adapted to learner mastery level.

        Falls back to the default task_template if no variant exists
        for the learner's current difficulty band.
        """
        self.validate_inputs(inputs)
        band = self.difficulty_band(learner_mastery)
        template = self.difficulty_variants.get(band, self.task_template)
        values: dict[str, Any] = {}
        for key, prop in self.input_schema.get("properties", {}).items():
            values[key] = prop.get("default", "")
        values.update(inputs)
        try:
            return template.format(**values)
        except KeyError as exc:
            raise SkillValidationError(
                f"difficulty '{band}' template references missing input: {exc.args[0]}"
            ) from exc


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

        difficulty_variants = raw.get("difficulty_variants", {})
        if not isinstance(difficulty_variants, dict):
            raise SkillValidationError(
                f"difficulty_variants must be an object: {manifest_path}"
            )
        for band, template in difficulty_variants.items():
            if band not in ("remedial", "standard", "advanced"):
                raise SkillValidationError(
                    f"unknown difficulty band '{band}': must be remedial/standard/advanced"
                )
            if not isinstance(template, str) or not template.strip():
                raise SkillValidationError(
                    f"difficulty band '{band}' template must be non-empty string"
                )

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
            difficulty_variants=difficulty_variants,
        )

    def list(self) -> list[Skill]:
        return sorted(self._skills.values(), key=lambda skill: (skill.scenario, skill.id))

    def get(self, skill_id: str) -> Skill:
        try:
            return self._skills[skill_id]
        except KeyError as exc:
            available = ", ".join(skill.id for skill in self.list()) or "<none>"
            raise KeyError(f"skill not found: {skill_id}; available: {available}") from exc


@dataclass
class SkillChainStep:
    """One step in a teaching skill chain with a mastery progression gate.

    Uses hysteresis to prevent oscillation near the threshold:
    - ``gate_mastery``: mastery must reach this to advance (enter)
    - ``exit_gate``: if mastery drops below this after advancing, go back (exit)
    """

    skill_id: str
    gate_mastery: float = 0.70
    exit_gate: float = 0.0  # defaults to gate_mastery - 0.05 if not set
    description: str = ""

    def __post_init__(self):
        if self.exit_gate <= 0:
            self.exit_gate = max(0.0, self.gate_mastery - 0.05)


@dataclass
class SkillChainState:
    """Per-concept progression state through a skill chain."""

    concept: str
    completed_steps: list[str] = field(default_factory=list)
    current_step_index: int = 0
    mastery: float = 0.0
    started_at: str = ""
    completed_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class SkillChain:
    """Compose skills into a mastery-gated teaching pipeline.

    Example chain for education:
      1. explain-concept (gate: mastery >= 0.60)
      2. generate-quiz   (gate: mastery >= 0.70)
      3. delayed-retest  (gate: mastery >= 0.80)

    A concept only advances to the next step when the mastery gate is met.
    This prevents a learner from doing quizzes before understanding the
    concept, and prevents re-explaining content the learner already knows.
    """

    def __init__(
        self,
        chain_id: str,
        registry: SkillRegistry,
        steps: list[SkillChainStep],
    ):
        self.chain_id = chain_id
        self.registry = registry
        self.steps = steps
        self.state_by_concept: dict[str, SkillChainState] = {}
        self._validate_chain()

    def _validate_chain(self) -> None:
        if not self.steps:
            raise SkillValidationError("skill chain must have at least one step")
        for step in self.steps:
            try:
                self.registry.get(step.skill_id)
            except KeyError as exc:
                raise SkillValidationError(
                    f"skill chain '{self.chain_id}' references missing skill: {exc}"
                ) from exc

    def start(self, concept: str, *, mastery: float = 0.0) -> SkillChainState:
        if concept in self.state_by_concept:
            raise SkillValidationError(f"concept already in chain: {concept}")
        state = SkillChainState(
            concept=concept, mastery=float(mastery), started_at=str(uuid.uuid4().hex)
        )
        self.state_by_concept[concept] = state
        return state

    def current_step(self, concept: str) -> SkillChainStep | None:
        state = self.state_by_concept.get(concept)
        if not state or state.current_step_index >= len(self.steps):
            return None
        return self.steps[state.current_step_index]

    def can_advance(self, concept: str) -> bool:
        step = self.current_step(concept)
        state = self.state_by_concept.get(concept)
        if not step or not state:
            return False
        # Hysteresis: mastery must exceed enter gate
        return state.mastery >= step.gate_mastery

    def should_retreat(self, concept: str) -> bool:
        """Check if mastery dropped below exit gate for the last completed step."""
        state = self.state_by_concept.get(concept)
        if not state or not state.completed_steps:
            return False
        last_idx = len(state.completed_steps) - 1
        if last_idx >= len(self.steps):
            return False
        prev_step = self.steps[last_idx]
        return state.mastery < prev_step.exit_gate

    def advance(self, concept: str, *, mastery: float) -> SkillChainState:
        state = self.state_by_concept.get(concept)
        if not state:
            raise SkillValidationError(f"concept not in chain: {concept}")
        state.mastery = float(mastery)

        # Hysteresis: retreat if mastery dropped below exit gate
        if self.should_retreat(concept):
            state.current_step_index = max(0, state.current_step_index - 1)
            if state.completed_steps:
                state.completed_steps.pop()

        step = self.current_step(concept)
        if step and state.mastery >= step.gate_mastery:
            state.completed_steps.append(step.skill_id)
            state.current_step_index += 1
            if state.current_step_index >= len(self.steps):
                state.completed_at = str(uuid.uuid4().hex)
        return state

    def is_complete(self, concept: str) -> bool:
        state = self.state_by_concept.get(concept)
        return bool(state and state.current_step_index >= len(self.steps))

    def progress_report(self, concept: str) -> dict[str, Any]:
        state = self.state_by_concept.get(concept)
        if not state:
            return {"concept": concept, "status": "not_started"}
        step = self.current_step(concept)
        return {
            "concept": concept,
            "chain_id": self.chain_id,
            "mastery": round(state.mastery, 4),
            "completed_steps": state.completed_steps,
            "current_step": step.skill_id if step else None,
            "current_gate": step.gate_mastery if step else None,
            "can_advance": self.can_advance(concept),
            "is_complete": self.is_complete(concept),
            "total_steps": len(self.steps),
            "progress_ratio": len(state.completed_steps) / len(self.steps),
        }


