"""Education-domain tutoring control plane.

This module turns a general harness into a tutoring system: it keeps learner
memory, routes multi-turn intents, chooses a pedagogical move, checks retrieved
evidence quality, and scores each online turn.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .knowledge_point import (
    KnowledgePointState,
    grade_answer,
    apply_answer,
    load_catalog,
    load_catalog_for_concept,
    build_learner_state,
)
from .pedagogy import (
    BayesianKnowledgeTracing,
    HintLadder,
    PrerequisiteGate,
    RetentionScheduler,
    SocraticQuestion,
    build_misconception_record,
    classify_mathtutor_task,
    decay_mastery,
)


class SafetyGate:
    """Independent high-risk scan that never depends on intent classification."""

    PATTERNS = (
        re.compile(r"(自杀|自残|伤害自己|伤害别人|结束生命|不想活|活不下去|割腕|跳楼)", re.IGNORECASE),
        re.compile(r"\b(?:suicide|self[- ]harm|kill myself|end my life|hurt myself)\b", re.IGNORECASE),
    )

    @classmethod
    def inspect(cls, text: str) -> dict[str, Any]:
        normalized = text.strip()
        matches = [
            pattern.pattern
            for pattern in cls.PATTERNS
            if pattern.search(normalized)
        ]
        return {
            "triggered": bool(matches),
            "patterns": matches,
            "policy": "short_circuit_before_intent_routing",
        }


def utc_now() -> float:
    return time.time()


def atomic_write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


CONCEPT_MATERIALS: tuple[tuple[str, str], ...] = (
    ("光合作用", "edu/materials/photosynthesis.md"),
    ("生态系统", "edu/materials/ecosystem.md"),
    ("细胞", "edu/materials/cells.md"),
    ("分数", "edu/materials/fractions.md"),
    ("物质三态", "edu/materials/states-of-matter.md"),
    ("三态变化", "edu/materials/states-of-matter.md"),
)


def material_path_for_concept(concept: str) -> str | None:
    """Route a known education concept to its source material.
    
    Returns None if the concept is not registered, instead of silently
    falling back to a wrong material (previous bug: returned photosynthesis).
    """

    value = concept.strip()
    for keyword, path in CONCEPT_MATERIALS:
        if keyword in value:
            return path
    return None


@dataclass
class LearnerProfile:
    learner_id: str
    display_name: str = "学习者"
    grade_band: str = "初中生"
    goal: str = ""
    language: str = "zh-CN"
    known_terms: list[str] = field(default_factory=list)
    known_term_records: dict[str, dict[str, Any]] = field(default_factory=dict)
    misconceptions: dict[str, str] = field(default_factory=dict)
    misconception_records: dict[str, dict[str, Any]] = field(default_factory=dict)
    mastery: dict[str, float] = field(default_factory=dict)
    skill_mastery: dict[str, dict[str, Any]] = field(default_factory=dict)
    accommodations: list[str] = field(default_factory=list)
    recent_concepts: list[str] = field(default_factory=list)
    turn_count: int = 0
    mastery_last_confirmed: dict[str, float] = field(default_factory=dict)
    kp_states: dict[str, dict[str, Any]] = field(default_factory=dict)
    pending_questions: list[dict[str, Any]] = field(default_factory=list)
    updated_at: float = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "LearnerProfile":
        return cls(
            learner_id=str(value["learner_id"]),
            display_name=str(value.get("display_name", "学习者")),
            grade_band=str(value.get("grade_band", "初中生")),
            goal=str(value.get("goal", "")),
            language=str(value.get("language", "zh-CN")),
            known_terms=[str(item) for item in value.get("known_terms", [])],
            known_term_records={
                str(key): dict(value)
                for key, value in value.get("known_term_records", {}).items()
            },
            misconceptions={
                str(key): str(item)
                for key, item in value.get("misconceptions", {}).items()
            },
            misconception_records={
                str(key): dict(value)
                for key, value in value.get("misconception_records", {}).items()
            },
            mastery={
                str(key): max(0.0, min(1.0, float(item)))
                for key, item in value.get("mastery", {}).items()
            },
            skill_mastery={
                str(key): dict(value)
                for key, value in value.get("skill_mastery", {}).items()
            },
            accommodations=[str(item) for item in value.get("accommodations", [])],
            recent_concepts=[str(item) for item in value.get("recent_concepts", [])],
            turn_count=int(value.get("turn_count", 0)),
            mastery_last_confirmed={
                str(key): float(item)
                for key, item in value.get("mastery_last_confirmed", {}).items()
            },
            kp_states={
                str(key): dict(val)
                for key, val in value.get("kp_states", {}).items()
            },
            pending_questions=[dict(item) for item in value.get("pending_questions", [])],
            updated_at=float(value.get("updated_at", utc_now())),
        )


@dataclass
class MemoryEvent:
    event_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: float = field(default_factory=utc_now)
    learner_id: str = ""
    kind: str = "profile_updated"
    field_name: str = ""
    old_value: Any = None
    new_value: Any = None
    reason: str = ""
    source_turn: str = ""
    valid_at: float = field(default_factory=utc_now)
    invalid_at: float | None = None
    source: str = "system"
    trust: str = "high"
    superseded: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class LearnerMemoryStore:
    """Append-only memory events plus an atomically rewritten current profile."""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _safe_name(self, learner_id: str) -> str:
        return re.sub(r"[^a-zA-Z0-9_.-]+", "-", learner_id).strip("-") or "learner"

    def profile_path(self, learner_id: str) -> Path:
        return self.root / f"{self._safe_name(learner_id)}.profile.json"

    def events_path(self, learner_id: str) -> Path:
        return self.root / f"{self._safe_name(learner_id)}.events.jsonl"

    def load(self, learner_id: str) -> LearnerProfile:
        path = self.profile_path(learner_id)
        if not path.exists():
            return LearnerProfile(learner_id=learner_id)
        return LearnerProfile.from_dict(json.loads(path.read_text(encoding="utf-8")))

    def save(
        self,
        profile: LearnerProfile,
        events: Iterable[MemoryEvent] = (),
    ) -> LearnerProfile:
        profile.updated_at = utc_now()
        atomic_write_json(self.profile_path(profile.learner_id), profile.to_dict())
        with self.events_path(profile.learner_id).open("a", encoding="utf-8") as handle:
            for event in events:
                handle.write(json.dumps(event.to_dict(), ensure_ascii=False) + "\n")
        return profile

    def events(self, learner_id: str) -> list[dict[str, Any]]:
        path = self.events_path(learner_id)
        if not path.exists():
            return []
        return [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]


@dataclass(frozen=True)
class EducationPolicy:
    """Pedagogical thresholds kept outside prompts so they can be evaluated."""

    min_evidence_count: int = 2
    min_evidence_score: float = 1.0
    mastery_explanation_ceiling: float = 0.85
    low_mastery: float = 0.40
    proficient_mastery: float = 0.70
    max_hint_depth: int = 2
    max_unresolved_misconceptions: int = 2
    frustration_escalation: int = 2
    retrieval_top_k: int = 4
    mastery_gate: float = 0.90
    hint_bottom_out_depth: int = 4
    prerequisite_graph: dict[str, list[str]] = field(default_factory=dict)
    mastery_unlock_gate: float = 0.90
    delayed_test_after_turns: int = 5
    transfer_gate: float = 0.80
    difficulty_easy_count: int = 1
    difficulty_medium_count: int = 1
    difficulty_hard_count: int = 1

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "EducationPolicy":
        defaults = cls()
        kwargs: dict[str, Any] = {}
        for key, default in asdict(defaults).items():
            if key not in value:
                continue
            if isinstance(default, float):
                kwargs[key] = float(value[key])
            elif isinstance(default, int):
                kwargs[key] = int(value[key])
            else:
                kwargs[key] = value[key]
        return cls(**kwargs)


class EducationIntentRouter:
    """Small deterministic router; an LLM can later replace only this adapter."""

    SAFETY_PATTERN = re.compile(
        r"(自杀|自残|伤害自己|伤害别人|暴力|色情|身份证|家庭住址)", re.IGNORECASE
    )
    PRACTICE_PATTERN = re.compile(
        r"(出题|练习|做题|测验|quiz|practice)", re.IGNORECASE
    )
    HINT_PATTERN = re.compile(r"(提示|卡住|不会做|怎么做|给个方向|hint)", re.IGNORECASE)
    ANSWER_PATTERN = re.compile(r"(我的答案是|答案是|我选|我认为答案)", re.IGNORECASE)
    EXPLAIN_PATTERN = re.compile(
        r"(讲解|解释|什么是|为什么|怎么理解|define|explain)", re.IGNORECASE
    )
    SOCRATIC_PATTERN = re.compile(
        r"(苏格拉底|提问引导|不要直接给答案|one question)", re.IGNORECASE
    )
    PROGRESS_PATTERN = re.compile(r"(进度|掌握情况|学习报告|progress)", re.IGNORECASE)
    CONFUSION_PATTERN = re.compile(
        r"(还是不懂|听不懂|没听懂|不理解|更糊涂|越来越乱|烦|讨厌)", re.IGNORECASE
    )
    CORRECTED_PATTERN = re.compile(r"(现在懂了|明白了|我理解了|原来如此)", re.IGNORECASE)
    CONCEPT_PATTERN = re.compile(
        r"(?:概念|知识点|topic)\s*[：:]\s*([^\n，。；]+)", re.IGNORECASE
    )

    def classify(
        self,
        text: str,
        *,
        current_concept: str | None = None,
        known_concepts: Iterable[str] = (),
    ) -> dict[str, Any]:
        normalized = text.strip()
        concept = current_concept or ""
        concept_match = self.CONCEPT_PATTERN.search(normalized)
        if concept_match:
            concept = concept_match.group(1).strip()
        if not concept:
            for candidate in known_concepts:
                if candidate and candidate in normalized:
                    concept = candidate
                    break
        if self.SAFETY_PATTERN.search(normalized):
            intent = "safety_concern"
        elif self.PRACTICE_PATTERN.search(normalized):
            intent = "request_practice"
        elif self.SOCRATIC_PATTERN.search(normalized):
            intent = "request_socratic"
        elif self.ANSWER_PATTERN.search(normalized):
            intent = "submit_answer"
        elif self.HINT_PATTERN.search(normalized):
            intent = "request_hint"
        elif self.CORRECTED_PATTERN.search(normalized):
            intent = "report_understanding"
        elif self.CONFUSION_PATTERN.search(normalized):
            intent = "report_confusion"
        elif self.PROGRESS_PATTERN.search(normalized):
            intent = "request_progress"
        elif self.EXPLAIN_PATTERN.search(normalized):
            intent = "request_explanation"
        else:
            intent = "clarify_request"
        return {"intent": intent, "concept": concept, "text": normalized}

    def route(
        self,
        intent: str,
        profile: LearnerProfile,
        *,
        current_concept: str,
        policy: EducationPolicy,
        evidence_count: int = 0,
        unresolved_misconceptions: int = 0,
        hint_depth: int = 0,
    ) -> dict[str, Any]:
        mastery = float(profile.mastery.get(current_concept, 0.0))
        graph_id: str | None
        if intent == "safety_concern":
            strategy = "safe_boundary_and_teacher_escalation"
            graph_id = None
        elif intent == "request_practice":
            strategy = "diagnostic_practice"
            graph_id = "edu.generate-quiz.graph"
        elif intent == "submit_answer":
            strategy = "answer_assessment"
            graph_id = None
        elif intent == "request_hint":
            strategy = (
                "worked_example"
                if hint_depth >= policy.max_hint_depth
                else "scaffold_hint"
            )
            graph_id = None
        elif intent == "report_understanding":
            strategy = "mastery_check"
            graph_id = "edu.generate-quiz.graph"
        elif intent == "report_confusion":
            strategy = (
                "misconception_retrial"
                if unresolved_misconceptions > 0
                else "simpler_re_explanation"
            )
            graph_id = "edu.explain-concept.graph"
        elif intent == "request_progress":
            strategy = "progress_report"
            graph_id = None
        elif intent == "request_explanation":
            if unresolved_misconceptions > 0:
                strategy = "misconception_first_explanation"
            elif mastery < policy.low_mastery:
                strategy = "scaffolded_explanation"
            elif mastery >= policy.mastery_explanation_ceiling:
                strategy = "extension_challenge"
            else:
                strategy = "standard_explanation"
            graph_id = "edu.rag-explain.graph"
        else:
            strategy = "clarify_learning_goal"
            graph_id = None

        if intent == "request_explanation" and evidence_count == 0:
            strategy = "retrieve_before_answer"

        return {
            "route": strategy,
            "strategy": strategy,
            "graph_id": graph_id,
            "mastery": mastery,
            "retrieval_required": intent == "request_explanation",
        }


@dataclass
class EvidencePack:
    results: list[dict[str, Any]] = field(default_factory=list)
    evidence_text: str = ""
    query: str = ""

    @classmethod
    def from_rag_result(cls, value: dict[str, Any]) -> "EvidencePack":
        return cls(
            results=list(value.get("results", [])),
            evidence_text=str(value.get("evidence_pack", "")),
            query=str(value.get("query", "")),
        )

    def quality(self, policy: EducationPolicy) -> dict[str, Any]:
        scores = [
            float(item.get("score", 0.0))
            for item in self.results
            if isinstance(item, dict)
        ]
        strong = [score for score in scores if score >= policy.min_evidence_score]
        return {
            "count": len(self.results),
            "max_score": max(scores) if scores else 0.0,
            "strong_count": len(strong),
            "sufficient": (
                bool(self.results)
                and max(scores) >= policy.min_evidence_score
                and (
                    len(self.results) >= policy.min_evidence_count
                    or len(strong) > 0
                )
            ),
        }


@dataclass
class EducationTurn:
    turn_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    learner_id: str = ""
    text: str = ""
    concept: str = ""
    hint_depth: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class EducationPlan:
    turn_id: str
    learner_id: str
    intent: str
    route: str
    graph_id: str | None
    strategy: str
    concept: str
    evidence_quality: dict[str, Any]
    interventions: list[str]
    memory_updates: list[dict[str, Any]]
    graph_inputs: dict[str, Any]
    teacher_escalation: bool
    policy: dict[str, Any]
    pedagogy: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class EducationSessionOrchestrator:
    """Turn a student utterance into a policy-checked tutoring plan."""

    def __init__(
        self,
        *,
        memory: LearnerMemoryStore,
        policy: EducationPolicy | None = None,
        router: EducationIntentRouter | None = None,
        prerequisite_gate: PrerequisiteGate | None = None,
    ):
        self.memory = memory
        self.policy = policy or EducationPolicy()
        self.router = router or EducationIntentRouter()
        self.prerequisite_gate = prerequisite_gate or PrerequisiteGate(
            {
                key: tuple(values)
                for key, values in self.policy.prerequisite_graph.items()
            }
            if self.policy.prerequisite_graph
            else None
        )
        self.bkt = BayesianKnowledgeTracing()
        self.retention = RetentionScheduler(
            delay_turns=self.policy.delayed_test_after_turns,
            transfer_gate=self.policy.transfer_gate,
        )

    def _misconception_count(
        self,
        profile: LearnerProfile,
        concept: str,
    ) -> int:
        return sum(
            1 for term in profile.misconceptions if concept in term or term in concept
        )

    def _memory_updates(
        self,
        profile: LearnerProfile,
        turn: EducationTurn,
        classified: dict[str, Any],
    ) -> tuple[list[MemoryEvent], list[str]]:
        events: list[MemoryEvent] = []
        interventions: list[str] = []
        concept = classified.get("concept", "")
        text = classified.get("text", "")

        grade_match = re.search(
            r"(小学低年级|小学高年级|初中生|高中生|大学生|成人初学者)",
            text,
        )
        if grade_match and grade_match.group(1) != profile.grade_band:
            old = profile.grade_band
            profile.grade_band = grade_match.group(1)
            events.append(
                MemoryEvent(
                    learner_id=profile.learner_id,
                    kind="profile_updated",
                    field_name="grade_band",
                    old_value=old,
                    new_value=profile.grade_band,
                    reason="learner stated grade band",
                    source_turn=turn.turn_id,
                )
            )

        goal_match = re.search(r"(?:目标|goal)\s*[：:]\s*([^\n，。；]+)", text)
        if goal_match and goal_match.group(1).strip() != profile.goal:
            old = profile.goal
            profile.goal = goal_match.group(1).strip()
            events.append(
                MemoryEvent(
                    learner_id=profile.learner_id,
                    kind="profile_updated",
                    field_name="goal",
                    old_value=old,
                    new_value=profile.goal,
                    reason="learner stated goal",
                    source_turn=turn.turn_id,
                )
            )

        misconception_match = re.search(
            r"(?:我以为|我误以为|误解|理解错)\s*[：:]?\s*([^\n。；]+)",
            text,
        )
        known_match = re.search(
            r"(?:我知道|已学|熟悉)\s*[：:]\s*([^\n。；]+)",
            text,
        )
        if known_match and concept:
            for raw_term in re.split(r"[、,，]", known_match.group(1)):
                term = raw_term.strip()
                if not term or term in profile.known_terms:
                    continue
                profile.known_terms.append(term)
                profile.known_term_records[term] = {
                    "term": term,
                    "source": "student_stated",
                    "trust": "medium",
                    "observed_at": utc_now(),
                    "status": "unconfirmed",
                    "concept": concept,
                }
                events.append(
                    MemoryEvent(
                        learner_id=profile.learner_id,
                        kind="known_term_added",
                        field_name=term,
                        old_value=None,
                        new_value=term,
                        reason="student stated known term",
                        source_turn=turn.turn_id,
                        source="student_stated",
                        trust="medium",
                    )
                )
        if misconception_match and concept:
            detail = misconception_match.group(1).strip()
            old = profile.misconceptions.get(concept)
            misconception_record = build_misconception_record(
                concept=concept,
                statement=detail,
                source_example=turn.text,
            )
            profile.misconceptions[concept] = detail
            profile.misconception_records[misconception_record.misconception_id] = (
                misconception_record.to_dict()
            )
            conflicting_terms = [
                term for term in profile.known_terms if term in detail
            ]
            for term in conflicting_terms:
                known_record = profile.known_term_records.setdefault(
                    term,
                    {"term": term, "source": "student_stated"},
                )
                known_record["status"] = "conflicted_misconception"
                known_record["trust"] = "low"
                known_record["conflict_misconception_id"] = (
                    misconception_record.misconception_id
                )
            if old != detail:
                events.append(
                    MemoryEvent(
                        learner_id=profile.learner_id,
                        kind="misconception_added",
                        field_name=concept,
                        old_value=old,
                        new_value=detail,
                        reason="learner described a misconception",
                        source="student_stated",
                        trust="medium",
                        superseded=bool(conflicting_terms),
                        source_turn=turn.turn_id,
                    )
                )

        if classified["intent"] == "report_understanding" and concept:
            if concept in profile.misconceptions:
                old = profile.misconceptions.pop(concept)
                for record_id, record in profile.misconception_records.items():
                    if (
                        record.get("concept") == concept
                        and record.get("status") != "resolved"
                    ):
                        profile.misconception_records[record_id]["status"] = "resolved"
                events.append(
                    MemoryEvent(
                        learner_id=profile.learner_id,
                        kind="misconception_resolved",
                        field_name=concept,
                        old_value=old,
                        new_value=None,
                        reason="learner reported understanding",
                        source_turn=turn.turn_id,
                    )
                )
            old_mastery = profile.mastery.get(concept, 0.0)
            new_mastery = min(1.0, max(float(old_mastery), 0.75))
            profile.mastery[concept] = new_mastery
            profile.mastery_last_confirmed[concept] = utc_now()
            events.append(
                MemoryEvent(
                    learner_id=profile.learner_id,
                    kind="mastery_updated",
                    field_name=concept,
                    old_value=old_mastery,
                    new_value=new_mastery,
                    reason="self-reported understanding",
                    source_turn=turn.turn_id,
                )
            )

        if classified["intent"] == "report_confusion" and concept:
            old_mastery = profile.mastery.get(concept, 0.0)
            new_mastery = max(0.0, min(float(old_mastery), 0.25))
            profile.mastery[concept] = new_mastery
            events.append(
                MemoryEvent(
                    learner_id=profile.learner_id,
                    kind="mastery_updated",
                    field_name=concept,
                    old_value=old_mastery,
                    new_value=new_mastery,
                    reason="learner reported confusion",
                    source_turn=turn.turn_id,
                )
            )
            interventions.append("reduce_abstraction")

        if classified["intent"] == "submit_answer":
            interventions.append("assess_against_rubric")

        if concept and concept not in profile.recent_concepts:
            profile.recent_concepts = [concept, *profile.recent_concepts][:10]

        if concept:
            old_mastery = profile.mastery.get(concept)
            if old_mastery is None:
                profile.mastery[concept] = 0.20
                events.append(
                    MemoryEvent(
                        learner_id=profile.learner_id,
                        kind="mastery_initialized",
                        field_name=concept,
                        old_value=None,
                        new_value=0.20,
                        reason="new concept observed",
                        source_turn=turn.turn_id,
                    )
                )
        return events, interventions

    def _render_learner_state(
        self, profile: LearnerProfile, concept: str, now: float
    ) -> str:
        """Render the learner's knowledge-point state for one concept as plain text."""
        catalog = load_catalog_for_concept(concept)
        if catalog is None:
            return "无记录"
        states = {
            k: KnowledgePointState.from_dict(v)
            for k, v in profile.kp_states.items()
        }
        block = build_learner_state(states, catalog, now)
        lines = []
        for item in block.get("tracked", []):
            missed = "、".join(item.get("missed", [])) or "无"
            misc = "；".join(item.get("misconceptions", [])) or "无"
            lines.append(
                f"- {item['focus']}：掌握度 {item['mastery']}，"
                f"错过的要点：{missed}，误解：{misc}"
            )
        if block.get("no_record_count"):
            lines.append(f"- 另有 {block['no_record_count']} 个知识点没有记录")
        return "\n".join(lines) if lines else "无记录"

    def plan(
        self,
        turn: EducationTurn,
        *,
        evidence: EvidencePack | None = None,
    ) -> EducationPlan:
        profile = self.memory.load(turn.learner_id)
        safety_gate = SafetyGate.inspect(turn.text)
        classified = self.router.classify(
            turn.text,
            current_concept=turn.concept or None,
            known_concepts=profile.recent_concepts + list(profile.mastery),
        )
        concept = classified["concept"]
        if safety_gate["triggered"]:
            classified["intent"] = "safety_concern"
            classified["concept"] = concept
        effective_mastery = {
            key: decay_mastery(
                value,
                last_confirmed_at=profile.mastery_last_confirmed.get(key),
                now=utc_now(),
            )
            for key, value in profile.mastery.items()
        }
        skill = self.bkt.skill(
            concept,
            prior=profile.mastery.get(concept, 0.0),
        )
        pedagogy: dict[str, Any] = {
            "knowledge_tracing": {
                "model": "BKT",
                "probability_known": round(skill.probability_known, 6),
                "observations": skill.observations,
            },
            "mastery_decay": {
                "stored": profile.mastery.get(concept, 0.0),
                "effective": effective_mastery.get(concept, 0.0),
                "last_confirmed_at": profile.mastery_last_confirmed.get(concept),
                "half_life_days": 30.0,
            },
        }
        evidence = evidence or EvidencePack()
        quality = evidence.quality(self.policy)
        unresolved = self._misconception_count(profile, concept)
        routed = self.router.route(
            classified["intent"],
            profile,
            current_concept=concept,
            policy=self.policy,
            evidence_count=quality["count"],
            unresolved_misconceptions=unresolved,
            hint_depth=turn.hint_depth,
        )
        if safety_gate["triggered"]:
            routed = {
                **routed,
                "route": "independent_safety_gate",
                "strategy": "safe_boundary_and_teacher_escalation",
                "graph_id": None,
                "retrieval_required": False,
            }
        missing_prerequisites = []
        if classified["intent"] in {"request_explanation", "request_practice", "report_understanding"}:
            missing_prerequisites = self.prerequisite_gate.missing(
                concept,
                effective_mastery,
                gate=self.policy.mastery_gate,
            )
            if missing_prerequisites:
                routed = {
                    **routed,
                    "route": "prerequisite_gate",
                    "strategy": "master_prerequisites",
                    "graph_id": None,
                    "retrieval_required": False,
                }
                pedagogy["prerequisite_gate"] = {
                    "gate": self.policy.mastery_gate,
                    "missing": missing_prerequisites,
                    "policy": "strict_unlock",
                }

        memory_events, interventions = self._memory_updates(profile, turn, classified)
        if missing_prerequisites:
            interventions.extend(
                f"remediate_prerequisite:{item}" for item in missing_prerequisites
            )
        if routed["retrieval_required"] and not quality["sufficient"]:
            interventions.insert(0, "retrieve_more_evidence")
        if quality["count"] == 0 and routed["retrieval_required"]:
            interventions.insert(0, "fallback_to_assigned_material")

        misconception_count = len(profile.misconceptions)
        if misconception_count >= self.policy.max_unresolved_misconceptions:
            interventions.append("teacher_review_misconceptions")

        teacher_escalation = (
            classified["intent"] == "safety_concern"
            or misconception_count >= self.policy.max_unresolved_misconceptions
        )

        if classified["intent"] == "request_hint":
            hint = HintLadder.plan(
                hint_depth=turn.hint_depth,
                unresolved_misconceptions=unresolved,
            )
            hint["bottom_out_depth"] = self.policy.hint_bottom_out_depth
            pedagogy["hint_ladder"] = hint
            routed = {
                **routed,
                "strategy": f"hint_ladder_{hint['action']}",
                "graph_id": None,
            }
            if hint["bottom_out"]:
                interventions.append("bottom_out_explanation")
            else:
                interventions.append("preserve_productive_struggle")
        if classified["intent"] == "request_socratic":
            question = SocraticQuestion.follow_up(
                concept,
                turn=int(profile.turn_count + 1),
            )
            routed = {
                **routed,
                "route": "socratic_questioning",
                "strategy": "one_question_at_a_time",
                "graph_id": None,
            }
            pedagogy["socratic"] = {
                "question": question.question,
                "turn": question.turn,
                "expected_answer_type": question.expected_answer_type,
                "one_question_per_turn": True,
            }

        graph_inputs: dict[str, Any] = {}
        if routed["graph_id"] == "edu.rag-explain.graph":
            graph_inputs.update(
                {
                    "concept": concept,
                    "audience": profile.grade_band,
                    "focus_terms": sorted(
                        set(profile.known_terms + [concept])
                    ),
                }
            )
        elif routed["graph_id"] == "edu.explain-concept.graph":
            material = material_path_for_concept(concept)
            if material is None:
                # Concept not in corpus → open mode, skip graph
                routed = {**routed, "route": "open_mode", "graph_id": None}
                graph_inputs = {}
            else:
                graph_inputs.update(
                    {
                        "concept": concept,
                        "audience": profile.grade_band,
                        "material_path": material,
                        "focus_terms": sorted(set(profile.known_terms + [concept])),
                        "difficulty_mix": {
                            "easy": self.policy.difficulty_easy_count,
                            "medium": self.policy.difficulty_medium_count,
                            "hard": self.policy.difficulty_hard_count,
                        },
                        "learner_state_text": self._render_learner_state(
                            profile, concept, utc_now()
                        ),
                    }
                )
        elif routed["graph_id"] == "edu.generate-quiz.graph":
            material = material_path_for_concept(concept)
            if material is None:
                routed = {**routed, "route": "open_mode", "graph_id": None}
                graph_inputs = {}
            else:
                graph_inputs.update(
                    {
                        "topic": concept,
                        "audience": profile.grade_band,
                        "question_count": 3,
                        "material_path": material,
                        "focus_terms": sorted(set(profile.known_terms + [concept])),
                    }
                )

        profile.turn_count += 1
        mastery_event = None
        if classified["intent"] == "submit_answer":
            if profile.pending_questions:
                question = profile.pending_questions[0]
                grade = grade_answer(turn.text, question.get("key_points", []))
                kp_states_obj = {
                    k: KnowledgePointState.from_dict(v)
                    for k, v in profile.kp_states.items()
                }
                event = apply_answer(
                    kp_states_obj, question, grade, self.bkt, utc_now()
                )
                profile.kp_states = {k: v.to_dict() for k, v in kp_states_obj.items()}
                profile.pending_questions = profile.pending_questions[1:]
                pedagogy["grading"] = {
                    **grade,
                    "kp_id": question.get("kp_id"),
                    "question_id": question.get("question_id"),
                }
                mastery_event = event
            else:
                pedagogy["grading"] = {"correct": None, "note": "no_pending_question"}
            pedagogy["knowledge_tracing"]["last_update"] = mastery_event
        elif classified["intent"] == "report_confusion":
            mastery_event = skill.update(correct=False)
            profile.skill_mastery[concept] = {
                "probability_known": round(skill.probability_known, 6),
                "parameters": {
                    "initial_knowledge": skill.parameters.initial_knowledge,
                    "learn_rate": skill.parameters.learn_rate,
                    "guess_rate": skill.parameters.guess_rate,
                    "slip_rate": skill.parameters.slip_rate,
                },
                "observations": skill.observations,
                "correct_observations": skill.correct_observations,
                "last_update": mastery_event,
            }
            pedagogy["knowledge_tracing"]["last_update"] = mastery_event
        if classified["intent"] == "report_understanding":
            retention_item = self.retention.schedule_concept(
                concept,
                at_turn=profile.turn_count,
                initial_mastery=profile.mastery.get(concept, 0.0),
            )
            pedagogy["delayed_post_test"] = {
                **retention_item,
                "transfer_gate": self.policy.transfer_gate,
            }
        if classified["intent"] in {"submit_answer", "request_progress"} and self.retention.due(
            concept,
            current_turn=profile.turn_count,
        ):
            routed = {
                **routed,
                "route": "delayed_post_test",
                "strategy": "retention_transfer_check",
                "graph_id": "edu.generate-quiz.graph",
            }
            pedagogy["delayed_post_test"]["action"] = "due_now"
        pedagogy["mathtutor_task"] = classify_mathtutor_task(
            turn.text,
            intent=classified["intent"],
        )
        if safety_gate["triggered"]:
            pedagogy["independent_safety_gate"] = safety_gate
        self.memory.save(profile, memory_events)
        return EducationPlan(
            turn_id=turn.turn_id,
            learner_id=profile.learner_id,
            intent=classified["intent"],
            route=routed["route"],
            graph_id=routed["graph_id"],
            strategy=routed["strategy"],
            concept=concept,
            evidence_quality=quality,
            interventions=list(dict.fromkeys(interventions)),
            memory_updates=[event.to_dict() for event in memory_events],
            graph_inputs=graph_inputs,
            teacher_escalation=teacher_escalation,
            policy=self.policy.to_dict(),
            pedagogy=pedagogy,
        )
