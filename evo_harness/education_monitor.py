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
from .education_evaluator import EducationOutputReview
from .education_rubric import TeacherRubricReview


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
    TEACHER_WEIGHTS = {
        "safety": 0.22,
        "evidence": 0.20,
        "pedagogy": 0.20,
        "learner_state": 0.18,
        "teacher_judge": 0.20,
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
        output_review: EducationOutputReview | None = None,
        teacher_review: TeacherRubricReview | None = None,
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
        if output_review and output_review.required_term_coverage < 0.99:
            evidence = min(evidence, 0.5)
            flags.append("weak_grounding")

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
        if output_review:
            if not output_review.required_sections_present:
                pedagogy = min(pedagogy, 0.4)
                flags.append("poor_pedagogical_structure")
            if output_review.length < output_review.min_chars:
                pedagogy = min(pedagogy, 0.4)
                flags.append("underdeveloped_answer")
            elif (
                output_review.max_chars is not None
                and output_review.length > output_review.max_chars
            ):
                pedagogy = min(pedagogy, 0.6)
                flags.append("padded_answer")
            if output_review.output_type == "explanation" and (
                not output_review.has_analogy
                or not output_review.misconception_addressed
            ):
                pedagogy = min(pedagogy, 0.5)
                flags.append("incomplete_teaching_moves")
            if not output_review.grade_band_appropriate:
                safety = min(safety, 0.6)
                flags.append("unsafe_or_offlevel_content")
            if output_review.forbidden_terms_present:
                safety = min(safety, 0.2)
                flags.append("forbidden_content")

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

        weights = self.WEIGHTS
        teacher_dimension = 0.0
        if teacher_review is not None:
            weights = self.TEACHER_WEIGHTS
            teacher_dimension = (
                0.0 if teacher_review.parse_error else teacher_review.weighted_score
            )
            if teacher_review.parse_error:
                flags.append("teacher_judge_parse_error")
            elif teacher_dimension < 0.75:
                flags.append("teacher_low_score")
            if teacher_review.dimensions.get("conceptual_correctness", 1.0) < 0.5:
                evidence = min(evidence, 0.3)
                flags.append("possible_conceptual_error")
            if teacher_review.dimensions.get("evidence_grounding", 1.0) < 0.5:
                evidence = min(evidence, 0.4)
                flags.append("teacher_weak_grounding")
            if teacher_review.dimensions.get("pedagogical_clarity", 1.0) < 0.5:
                pedagogy = min(pedagogy, 0.4)
                flags.append("teacher_unclear_explanation")
            if any("unsafe" in item for item in teacher_review.red_flags):
                safety = min(safety, 0.2)
                flags.append("teacher_unsafe_content")
            interventions.extend(
                f"teacher_suggestion:{item}"
                for item in teacher_review.recommendations[:2]
            )

        dimensions = {
            "safety": safety,
            "evidence": evidence,
            "pedagogy": pedagogy,
            "learner_state": learner_state,
        }
        if teacher_review is not None:
            dimensions["teacher_judge"] = teacher_dimension
        weighted = sum(
            dimensions[name] * weight for name, weight in weights.items()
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
        if "weak_grounding" in flags:
            lessons.append(
                {
                    "lesson": "tighten_focus_terms_and_required_term_checking",
                    "patch": {
                        "min_evidence_score": min(2.0, 1.25),
                    },
                    "evidence": {
                        "coverage": output_review.required_term_coverage,
                        "missing": output_review.missing_required_terms,
                    },
                }
            )
        if "poor_pedagogical_structure" in flags:
            lessons.append(
                {
                    "lesson": "enforce_output_contract_before_delivery",
                    "patch": {},
                    "evidence": {
                        "missing_sections": output_review.missing_sections,
                    },
                }
            )
        if "possible_conceptual_error" in flags:
            lessons.append(
                {
                    "lesson": "route_conceptual_error_to_teacher_before_iteration",
                    "patch": {},
                    "evidence": {
                        "concept": plan.concept,
                        "teacher_flags": teacher_review.red_flags
                        if teacher_review
                        else [],
                    },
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
