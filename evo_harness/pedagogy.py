"""Evidence-informed pedagogy primitives.

These are deliberately small and explainable.  BKT is preferred over LSTM/ATT
knowledge tracing in this harness because a tutoring controller must explain why
mastery changed and must work from cold-start, not from a large answer sequence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class BKTParameters:
    initial_knowledge: float = 0.20
    learn_rate: float = 0.15
    guess_rate: float = 0.20
    slip_rate: float = 0.10

    def __post_init__(self) -> None:
        for name in ("initial_knowledge", "learn_rate", "guess_rate", "slip_rate"):
            value = float(getattr(self, name))
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be in [0,1]")


@dataclass
class SkillMastery:
    concept: str
    probability_known: float
    parameters: BKTParameters
    observations: int = 0
    correct_observations: int = 0
    history: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def cold_start(cls, concept: str, parameters: BKTParameters) -> "SkillMastery":
        return cls(concept=concept, probability_known=parameters.initial_knowledge, parameters=parameters)

    def update(self, *, correct: bool) -> dict[str, Any]:
        p = self.probability_known
        g = self.parameters.guess_rate
        s = self.parameters.slip_rate
        if correct:
            likelihood = p * (1.0 - s) + (1.0 - p) * g
            posterior = (p * (1.0 - s)) / likelihood if likelihood else p
        else:
            likelihood = p * s + (1.0 - p) * (1.0 - g)
            posterior = (p * s) / likelihood if likelihood else p
        posterior = min(1.0, max(0.0, posterior))
        learned = posterior + self.parameters.learn_rate * (1.0 - posterior)
        learned = min(1.0, max(0.0, learned))
        before = self.probability_known
        self.probability_known = learned
        self.observations += 1
        self.correct_observations += int(correct)
        result = {
            "model": "BKT",
            "before": round(before, 6),
            "likelihood": round(likelihood, 6),
            "posterior": round(posterior, 6),
            "after_learn": round(learned, 6),
            "delta": round(learned - before, 6),
            "correct": correct,
        }
        self.history.append(result)
        return result


class BayesianKnowledgeTracing:
    def __init__(self, parameters: BKTParameters | None = None):
        self.parameters = parameters or BKTParameters()
        self.skills: dict[str, SkillMastery] = {}

    def skill(self, concept: str, prior: float | None = None) -> SkillMastery:
        if concept not in self.skills:
            start = self.parameters.initial_knowledge if prior is None else prior
            self.skills[concept] = SkillMastery(
                concept=concept,
                probability_known=min(1.0, max(0.0, float(start))),
                parameters=self.parameters,
            )
        return self.skills[concept]


class HintLadder:
    """Five-level elicitation ladder; bottom-out is a negative health signal."""

    LEVELS = {
        1: ("nudge", "只指出方向，不点名答案"),
        2: ("locate_concept", "定位需要回顾的概念"),
        3: ("first_step", "给出第一个可执行步骤"),
        4: ("partial_steps", "给出部分推理步骤"),
        5: ("bottom_out", "最终兜底解释"),
    }

    @classmethod
    def plan(cls, *, hint_depth: int, unresolved_misconceptions: int = 0) -> dict[str, Any]:
        depth = max(1, min(5, int(hint_depth) + 1))
        # A known misconception should stay one level lower than requested so
        # the student first confronts the faulty premise.
        if unresolved_misconceptions > 0 and depth > 1:
            depth -= 1
        level, action = cls.LEVELS[depth]
        level_name = {
            1: "nudge",
            2: "locate_concept",
            3: "first_step",
            4: "partial_steps",
            5: "bottom_out",
        }[depth]
        return {
            "level": level,
            "level_name": level_name,
            "action": action,
            "requested_depth": int(hint_depth),
            "delivered_depth": depth,
            "bottom_out": depth >= 5,
            "productive_struggle_preserved": depth < 5,
        }


DEFAULT_PREREQUISITES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("细胞分裂", ("细胞",)),
    ("光合作用", ("细胞",)),
    ("食物链", ("生态系统",)),
    ("百分比", ("分数",)),
)


class PrerequisiteGate:
    def __init__(self, graph: dict[str, tuple[str, ...]] | None = None):
        self.graph = graph or {concept: deps for concept, deps in DEFAULT_PREREQUISITES}

    def missing(
        self,
        concept: str,
        mastery: dict[str, float],
        *,
        gate: float = 0.90,
    ) -> list[str]:
        normalized = concept.strip()
        dependencies: list[str] = []
        dependencies = list(self.graph.get(normalized, ()))
        return [
            item for item in dependencies
            if float(mastery.get(item, 0.0)) < gate
        ]
