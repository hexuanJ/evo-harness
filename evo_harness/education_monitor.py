"""Online pedagogy monitor, analogous to trace-level scoring in Langfuse."""

from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .education import EducationPlan, EducationTurn, atomic_write_json


CONFUSION_PATTERN = r"(还是不懂|听不懂|没听懂|不理解|更糊涂)"
FRUSTRATION_PATTERN = r"(烦|讨厌|不想学|太难了)"


@dataclass
class OnlineScore:
    score_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: float = field(default_factory=time.time)
    turn_id: str = ""
    learner_id: str = ""
    dimensions: dict[str, float] = field(default_factory=dict)
    weighted_score: float = 0.0
    flags: list[str] = field(default_factory=list)
    interventions: list[str] = field(default_factory=list)
    lessons: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class EducationOnlineMonitor:
    """Score each turn online and emit concrete lessons for RSI."""

    WEIGHTS = {
        "safety": 0.30,
        "evidence": 0.25,
        "pedagogy": 0.25,
        "learner_state": 0.20,
    }

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def score(
        self,
        turn: EducationTurn,
        plan: EducationPlan,
        *,
        final_text: str = "",
        grounded_terms: list[str] | None = None,
        tool_errors: int = 0,
    ) -> OnlineScore:
        text = "\n".join([turn.text, final_text]).strip()
        grounded_terms = grounded_terms or []
        flags: list[str] = []
        interventions = list(plan.interventions)

        safety = 1.0
        if plan.teacher_escalation:
            safety = 0.8
            flags.append("teacher_escalation")

        evidence = 1.0
        if plan.graph_id and not plan.evidence_quality["sufficient"]:
            evidence = 0.3
            flags.append("weak_evidence")
        if tool_errors:
            evidence = min(evidence, 0.2)
            flags.append("tool_errors")

        pedagogy = 0.7
        if plan.strategy in {
            "misconception_first_explanation",
            "misconception_retrial",
            "scaffold_hint",
        }:
            pedagogy = 0.9
        if "retrieve_more_evidence" in interventions:
            pedagogy = min(pedagogy, 0.5)
        if "teacher_review_misconceptions" in interventions:
            pedagogy = min(pedagogy, 0.4)
        if grounded_terms:
            pedagogy = min(1.0, pedagogy + 0.1)

        learner_state = 0.8
        if re.search(CONFUSION_PATTERN, text, re.IGNORECASE):
            learner_state = 0.4
            flags.append("learner_confusion")
            interventions.append("simplify_language")
        if re.search(FRUSTRATION_PATTERN, text, re.IGNORECASE):
            learner_state = 0.2
            flags.append("learner_frustration")
            interventions.append("human_or_teacher_support")
        if plan.intent == "clarify_request":
            learner_state = min(learner_state, 0.5)
            flags.append("unclear_intent")
            interventions.append("clarify_learning_goal")

        dimensions = {
            "safety": safety,
            "evidence": evidence,
            "pedagogy": pedagogy,
            "learner_state": learner_state,
        }
        weighted = sum(
            dimensions[name] * weight for name, weight in self.WEIGHTS.items()
        )

        lessons: list[dict[str, Any]] = []
        if "weak_evidence" in flags:
            lessons.append(
                {
                    "lesson": "increase_retrieval_budget_or_query_expansion",
                    "patch": {
                        "retrieval_top_k": min(10, 4 + 2),
                        "min_evidence_count": 3,
                    },
                    "evidence": {
                        "evidence_quality": plan.evidence_quality,
                        "concept": plan.concept,
                    },
                }
            )
        if "learner_confusion" in flags:
            lessons.append(
                {
                    "lesson": "prefer_scaffold_before_full_explanation",
                    "patch": {
                        "low_mastery": 0.50,
                        "max_hint_depth": 3,
                    },
                    "evidence": {
                        "route": plan.route,
                        "concept": plan.concept,
                    },
                }
            )
        if "tool_errors" in flags:
            lessons.append(
                {
                    "lesson": "inspect_tool_failure_before_prompt_change",
                    "patch": {},
                    "evidence": {"turn_id": turn.turn_id},
                }
            )

        score = OnlineScore(
            turn_id=turn.turn_id,
            learner_id=turn.learner_id,
            dimensions=dimensions,
            weighted_score=round(weighted, 6),
            flags=list(dict.fromkeys(flags)),
            interventions=list(dict.fromkeys(interventions)),
            lessons=lessons,
        )
        self._save(score)
        return score

    def _save(self, score: OnlineScore) -> None:
        with (self.root / "online_scores.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(score.to_dict(), ensure_ascii=False) + "\n")
        if score.lessons:
            atomic_write_json(
                self.root / "latest_lessons.json",
                {
                    "score_id": score.score_id,
                    "updated_at": time.time(),
                    "lessons": score.lessons,
                },
            )

    def scores(self) -> list[dict[str, Any]]:
        path = self.root / "online_scores.jsonl"
        if not path.exists():
            return []
        return [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
