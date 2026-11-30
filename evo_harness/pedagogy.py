"""Evidence-informed pedagogy primitives.

These are deliberately small and explainable.  BKT is preferred over LSTM/ATT
knowledge tracing in this harness because a tutoring controller must explain why
mastery changed and must work from cold-start, not from a large answer sequence.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import math
import re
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

    def calibrate(
        self,
        sequences: dict[str, list[bool]],
        *,
        priors: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """Fit BKT parameters by grid search without external dependencies."""

        best = {
            "log_likelihood": float("-inf"),
            "initial_knowledge": self.parameters.initial_knowledge,
            "learn_rate": self.parameters.learn_rate,
            "guess_rate": self.parameters.guess_rate,
            "slip_rate": self.parameters.slip_rate,
            "observations": 0,
        }
        l0_values = [0.10, 0.20, 0.30, 0.40, 0.50]
        learn_values = [0.05, 0.10, 0.15, 0.20, 0.30]
        guess_values = [0.10, 0.15, 0.20, 0.25]
        slip_values = [0.05, 0.10, 0.15, 0.20]
        for initial in l0_values:
            for learn in learn_values:
                for guess in guess_values:
                    for slip in slip_values:
                        parameters = BKTParameters(
                            initial_knowledge=initial,
                            learn_rate=learn,
                            guess_rate=guess,
                            slip_rate=slip,
                        )
                        log_likelihood = 0.0
                        observations = 0
                        for concept, outcomes in sequences.items():
                            probability = (
                                priors or {}
                            ).get(concept, parameters.initial_knowledge)
                            for correct in outcomes:
                                probability = min(1.0, max(0.0, float(probability)))
                                if correct:
                                    probability_known = probability * (1.0 - slip)
                                    probability_unknown = (1.0 - probability) * guess
                                else:
                                    probability_known = probability * slip
                                    probability_unknown = (
                                        (1.0 - probability) * (1.0 - guess)
                                    )
                                denominator = probability_known + probability_unknown
                                likelihood = (
                                    probability_known / denominator
                                    if correct
                                    else probability_unknown / denominator
                                )
                                log_likelihood += math.log(max(likelihood, 1e-12))
                                posterior = probability_known / denominator
                                probability = posterior + learn * (1.0 - posterior)
                                observations += 1
                        if log_likelihood > best["log_likelihood"]:
                            best.update(
                                {
                                    "log_likelihood": round(log_likelihood, 8),
                                    "initial_knowledge": initial,
                                    "learn_rate": learn,
                                    "guess_rate": guess,
                                    "slip_rate": slip,
                                    "observations": observations,
                                }
                            )
        fitted = BKTParameters(
            initial_knowledge=best["initial_knowledge"],
            learn_rate=best["learn_rate"],
            guess_rate=best["guess_rate"],
            slip_rate=best["slip_rate"],
        )
        self.parameters = fitted
        self.skills.clear()
        return {**best, "method": "grid_search", "fitted_parameters": fitted}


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


@dataclass
class MisconceptionRecord:
    misconception_id: str
    concept: str
    statement: str
    source_example: str = ""
    root_cause: str = "uncategorized"
    diagnostic_signals: list[str] = field(default_factory=list)
    remediation: list[str] = field(default_factory=list)
    status: str = "active"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def build_misconception_record(
    *,
    concept: str,
    statement: str,
    source_example: str = "",
) -> MisconceptionRecord:
    text = f"{concept} {statement}".lower()
    signals: list[str] = []
    remediation: list[str] = []
    root_cause = "uncategorized"
    rules = [
        (
            ("细胞壁", "叶绿体", "动物细胞"),
            "confuses_plant_and_animal_cells",
            ["contrast_plant_animal_cell"],
            ["contrast_table", "structure_function_check"],
        ),
        (
            ("分母越大", "分数越大"),
            "denominator_size_misconception",
            ["equal_whole_check"],
            ["visual_fraction_model", "same_denominator_items"],
        ),
        (
            ("只需要光", "不需要二氧化碳", "不需要水"),
            "photosynthesis_inputs_misconception",
            ["input_output_check"],
            ["reaction_diagram", "missing_input_probe"],
        ),
        (
            ("运动必须受力", "力维持运动"),
            "force_maintains_motion_misconception",
            ["frictionless_limit_case"],
            ["motion_diagram", "force_identification"],
        ),
    ]
    for keywords, cause, found_signals, found_remediation in rules:
        if any(keyword in text for keyword in keywords):
            root_cause = cause
            signals = list(found_signals)
            remediation = list(found_remediation)
            break
    misconception_id = "mcp-" + re.sub(
        r"[^a-z0-9]+",
        "-",
        f"{concept}-{root_cause}".lower(),
    ).strip("-")[:60]
    return MisconceptionRecord(
        misconception_id=misconception_id,
        concept=concept,
        statement=statement,
        source_example=source_example,
        root_cause=root_cause,
        diagnostic_signals=signals,
        remediation=remediation,
    )


@dataclass(frozen=True)
class SocraticQuestion:
    concept: str
    turn: int
    question: str
    expected_answer_type: str

    @classmethod
    def first(cls, concept: str) -> "SocraticQuestion":
        return cls(
            concept=concept,
            turn=1,
            question=f"先用一句话说明：你认为{concept}最核心的作用是什么？",
            expected_answer_type="short_explanation",
        )

    @classmethod
    def follow_up(cls, concept: str, turn: int) -> "SocraticQuestion":
        prompts = {
            2: f"你刚才的说法里，哪个结构或条件最重要？为什么？",
            3: f"如果缺少这个结构或条件，{concept}会发生什么变化？",
            4: f"举一个生活或实验中的例子来支持你的解释。",
        }
        return cls(
            concept=concept,
            turn=turn,
            question=prompts.get(turn, f"现在你能更准确地定义{concept}吗？"),
            expected_answer_type="short_explanation",
        )


@dataclass
class RetentionScheduler:
    delay_turns: int = 5
    transfer_gate: float = 0.80
    schedule: dict[str, dict[str, Any]] = field(default_factory=dict)
    results: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    def schedule_concept(
        self,
        concept: str,
        *,
        at_turn: int,
        initial_mastery: float,
    ) -> dict[str, Any]:
        item = {
            "concept": concept,
            "mastered_at_turn": at_turn,
            "due_turn": at_turn + self.delay_turns,
            "initial_mastery": round(float(initial_mastery), 6),
            "status": "scheduled",
        }
        self.schedule[concept] = item
        return item

    def due(
        self,
        concept: str,
        *,
        current_turn: int,
    ) -> bool:
        item = self.schedule.get(concept)
        return bool(item and current_turn >= int(item.get("due_turn", 0)))

    def record(
        self,
        concept: str,
        *,
        correct: bool,
        transferred: bool,
        mastery: float,
    ) -> dict[str, Any]:
        result = {
            "correct": bool(correct),
            "transferred": bool(transferred),
            "mastery": round(float(mastery), 6),
            "retained": bool(correct and mastery >= self.transfer_gate),
        }
        self.results.setdefault(concept, []).append(result)
        if self.schedule.get(concept):
            self.schedule[concept]["status"] = (
                "passed" if correct and transferred else "needs_review"
            )
        return result

    @staticmethod
    def summarize(results: list[dict[str, Any]]) -> dict[str, float | int]:
        count = len(results)
        retained = sum(int(item["retained"]) for item in results)
        transferred = sum(int(item["transferred"]) for item in results)
        return {
            "count": count,
            "retention_rate": retained / count if count else 0.0,
            "transfer_rate": transferred / count if count else 0.0,
        }


class AdaptiveRetentionScheduler:
    """SM-2-inspired spaced repetition with BKT mastery as the ease factor.

    Unlike the fixed-interval ``RetentionScheduler``, this scheduler adapts
    the interval based on the learner's last performance:

    - First recall: base interval (e.g. 3 turns)
    - Successful recall: interval *= easiness factor (derived from BKT mastery)
    - Failed recall: interval resets to base, easiness decreases slightly

    This means well-mastered concepts are tested less frequently, while
    struggling concepts are tested more often — matching how human memory
    actually works (Ebbinghaus + spaced repetition research).
    """

    def __init__(
        self,
        *,
        base_interval: int = 3,
        max_interval: int = 30,
        ease_floor: float = 1.3,
        ease_ceiling: float = 2.5,
        transfer_gate: float = 0.80,
    ):
        self.base_interval = max(1, base_interval)
        self.max_interval = max(self.base_interval, max_interval)
        self.ease_floor = ease_floor
        self.ease_ceiling = ease_ceiling
        self.transfer_gate = transfer_gate
        self.schedule: dict[str, dict[str, Any]] = {}
        self.results: dict[str, list[dict[str, Any]]] = {}

    def _ease_from_mastery(self, mastery: float) -> float:
        """Map BKT mastery [0,1] to SM-2 easiness factor [ease_floor, ease_ceiling]."""
        clamped = max(0.0, min(1.0, mastery))
        return self.ease_floor + clamped * (self.ease_ceiling - self.ease_floor)

    def schedule_concept(
        self,
        concept: str,
        *,
        at_turn: int,
        initial_mastery: float,
    ) -> dict[str, Any]:
        interval = self.base_interval
        item = {
            "concept": concept,
            "mastered_at_turn": at_turn,
            "due_turn": at_turn + interval,
            "interval": interval,
            "ease": round(self._ease_from_mastery(initial_mastery), 4),
            "repetitions": 0,
            "initial_mastery": round(float(initial_mastery), 6),
            "status": "scheduled",
        }
        self.schedule[concept] = item
        return item

    def due(self, concept: str, *, current_turn: int) -> bool:
        item = self.schedule.get(concept)
        return bool(item and current_turn >= int(item.get("due_turn", 0)))

    def record(
        self,
        concept: str,
        *,
        correct: bool,
        transferred: bool,
        mastery: float,
    ) -> dict[str, Any]:
        item = self.schedule.get(concept)
        if not item:
            item = self.schedule_concept(
                concept, at_turn=0, initial_mastery=float(mastery)
            )

        ease = float(item.get("ease", 2.0))
        repetitions = int(item.get("repetitions", 0))
        interval = int(item.get("interval", self.base_interval))

        if correct:
            repetitions += 1
            if repetitions == 1:
                interval = self.base_interval
            elif repetitions == 2:
                interval = self.base_interval * 3
            else:
                interval = round(interval * ease)
            interval = min(interval, self.max_interval)
            # BKT mastery is high → ease increases
            new_ease = ease + 0.1 if mastery >= self.transfer_gate else ease
            new_ease = min(new_ease, self.ease_ceiling)
        else:
            repetitions = 0
            interval = self.base_interval
            # Failed → ease decreases (concept appears sooner next time)
            new_ease = max(ease - 0.2, self.ease_floor)

        item["ease"] = round(new_ease, 4)
        item["repetitions"] = repetitions
        item["interval"] = interval
        item["due_turn"] = int(item.get("mastered_at_turn", 0)) + interval
        item["status"] = "passed" if correct and transferred else "needs_review"

        result = {
            "correct": bool(correct),
            "transferred": bool(transferred),
            "mastery": round(float(mastery), 6),
            "retained": bool(correct and mastery >= self.transfer_gate),
            "interval": interval,
            "ease": round(new_ease, 4),
            "repetitions": repetitions,
        }
        self.results.setdefault(concept, []).append(result)
        return result

    @staticmethod
    def summarize(results: list[dict[str, Any]]) -> dict[str, float | int]:
        count = len(results)
        retained = sum(int(item["retained"]) for item in results)
        transferred = sum(int(item["transferred"]) for item in results)
        avg_interval = (
            sum(item.get("interval", 0) for item in results) / count if count else 0.0
        )
        return {
            "count": count,
            "retention_rate": retained / count if count else 0.0,
            "transfer_rate": transferred / count if count else 0.0,
            "average_interval": round(avg_interval, 2),
        }

    def next_due_in(self, concept: str, *, current_turn: int) -> int:
        item = self.schedule.get(concept)
        if not item:
            return self.base_interval
        return max(0, int(item["due_turn"]) - current_turn)


MATHTUTOR_TASKS = {
    "problem_solving": "solve the task correctly",
    "socratic_questioning": "guide thinking with one question at a time",
    "student_solution_correctness": "judge whether a learner step is correct",
    "student_mistake_location": "identify the first faulty step",
    "student_mistake_correction": "repair the identified misconception",
    "hint_quality": "provide progressive hints without bottoming out early",
    "pedagogical_feedback": "give actionable feedback aligned to learner state",
}


def classify_mathtutor_task(text: str, *, intent: str | None = None) -> str:
    normalized = text.lower()
    if intent == "request_hint":
        return "hint_quality"
    if intent in {"submit_answer"} or any(word in normalized for word in ("我的答案", "答案是")):
        return "student_solution_correctness"
    if any(word in normalized for word in ("哪一步", "错在哪", "哪里错了")):
        return "student_mistake_location"
    if any(word in normalized for word in ("应该怎么改", "怎么纠正", "改正")):
        return "student_mistake_correction"
    if any(word in normalized for word in ("苏格拉底", "提问引导", "不要直接给答案")):
        return "socratic_questioning"
    if intent in {"request_explanation", "request_practice"}:
        return "problem_solving"
    return "pedagogical_feedback"


def decay_mastery(
    mastery: float,
    *,
    last_confirmed_at: float | None,
    now: float,
    half_life_days: float = 30.0,
) -> float:
    """Exponential retention decay; no timestamp means no decay yet."""

    if last_confirmed_at is None:
        return float(mastery)
    elapsed_days = max(0.0, (now - float(last_confirmed_at)) / 86400.0)
    decay = 0.5 ** (elapsed_days / max(0.1, half_life_days))
    return round(float(mastery) * decay, 6)
