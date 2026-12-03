"""Knowledge-point-driven explanation → quiz → grading → BKT update loop.

Each concept has a knowledge point catalog (JSON).  After the explanation
graph runs, conditionally generate check questions from the catalog.
When the student answers, grade against the catalog's key_points, update
BKT per kp_id, and write back to the learner profile.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .pedagogy import BayesianKnowledgeTracing


# ── Knowledge Point State ────────────────────────────────────────────

@dataclass
class KnowledgePointState:
    """BKT-tracked state for one knowledge point."""
    mastery: float = 0.2
    observations: int = 0
    correct: int = 0
    last_confirmed_at: float | None = None
    mastered_points: list[str] = field(default_factory=list)
    missed_points: list[str] = field(default_factory=list)
    unresolved_misconceptions: list[str] = field(default_factory=list)
    history: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "KnowledgePointState":
        return cls(
            mastery=float(value.get("mastery", 0.2)),
            observations=int(value.get("observations", 0)),
            correct=int(value.get("correct", 0)),
            last_confirmed_at=value.get("last_confirmed_at"),
            mastered_points=list(value.get("mastered_points", [])),
            missed_points=list(value.get("missed_points", [])),
            unresolved_misconceptions=list(value.get("unresolved_misconceptions", [])),
            history=list(value.get("history", [])),
        )


# ── Catalog loading and validation ──────────────────────────────────

def load_catalog(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


CATALOG_DIR = Path("evals/knowledge_points")


def load_catalog_for_concept(concept: str) -> dict[str, Any] | None:
    """Find the catalog whose concept name contains the given concept."""
    if not CATALOG_DIR.exists():
        return None
    for path in sorted(CATALOG_DIR.glob("*.json")):
        catalog = load_catalog(path)
        if concept and concept in catalog.get("concept", ""):
            return catalog
    return None


def validate_catalog(catalog: dict, material_text: str) -> list[str]:
    """Rule-based validation.  Empty list means the catalog is usable."""
    problems = []
    seen_ids = set()
    for kp in catalog.get("knowledge_points", []):
        kp_id = kp.get("kp_id", "")
        if not kp_id or " " in kp_id:
            problems.append(f"{kp_id}: kp_id must be a non-empty slug")
        if kp_id in seen_ids:
            problems.append(f"duplicate kp_id: {kp_id}")
        seen_ids.add(kp_id)
        material_lower = material_text.lower()
        for term in kp.get("key_terms", []):
            if term.lower() not in material_lower:
                problems.append(f"{kp_id}: key_term not in material: {term}")
        points = kp.get("key_points", [])
        if not (1 <= len(points) <= 6):
            problems.append(f"{kp_id}: need 1-6 key_points, got {len(points)}")
        for point in points:
            if not (2 <= len(point) <= 8):
                problems.append(f"{kp_id}: key_point length out of range: {point}")
        # Key_points should be short enough for substring matching in grading
        if any(len(p) > 10 for p in points):
            problems.append(f"{kp_id}: key_point too long for substring grading (max 10)")
    return problems


# ── Read-time decay ─────────────────────────────────────────────────

def effective_mastery(
    state: KnowledgePointState,
    now: float,
    half_life_days: float = 30.0,
) -> float:
    """Decayed mastery at read time.  Storage value is never modified."""
    if state.last_confirmed_at is None:
        return state.mastery
    elapsed_days = max(0.0, (now - state.last_confirmed_at) / 86400.0)
    return state.mastery * (0.5 ** (elapsed_days / max(0.1, half_life_days)))


# ── Learner state block for the planner ─────────────────────────────

def build_learner_state(
    profile_kp_states: dict[str, KnowledgePointState],
    catalog: dict,
    now: float,
    *,
    max_points: int = 3,
    max_items: int = 3,
) -> dict[str, Any]:
    """Compact learner state: only tracked points, only recent misses."""
    items = []
    tracked = []
    for kp in catalog.get("knowledge_points", []):
        st = profile_kp_states.get(kp["kp_id"])
        if st and st.observations > 0:
            tracked.append((kp, st))

    for kp, st in tracked[:max_points]:
        items.append({
            "kp_id": kp["kp_id"],
            "focus": kp["question_focus"],
            "mastery": round(effective_mastery(st, now), 2),
            "missed": st.missed_points[-max_items:],
            "misconceptions": st.unresolved_misconceptions[:max_items],
        })

    no_record = len(catalog.get("knowledge_points", [])) - len(tracked)
    state: dict[str, Any] = {"tracked": items}
    if no_record > 0:
        state["no_record_count"] = no_record
    return state


# ── Should we generate a quiz? ──────────────────────────────────────

def should_generate_quiz(
    catalog: dict,
    profile_kp_states: dict[str, KnowledgePointState],
    now: float,
    *,
    mastery_gate: float = 0.8,
    max_pending: int = 3,
    pending_count: int = 0,
) -> tuple[bool, list[str]]:
    """Decide whether to spend a model call on quiz generation."""
    if pending_count >= max_pending:
        return False, ["too_many_pending"]

    targets = []
    for kp in catalog.get("knowledge_points", []):
        st = profile_kp_states.get(kp["kp_id"])
        if st is None or st.observations == 0:
            targets.append(kp["kp_id"])
        elif effective_mastery(st, now) < mastery_gate:
            targets.append(kp["kp_id"])

    if not targets:
        return False, ["all_mastered"]
    return True, targets[:3]


# ── Validate generated questions ────────────────────────────────────

def validate_generated_questions(
    questions: list[dict],
    catalog: dict,
) -> tuple[list[dict], list[str]]:
    """Keep only questions whose kp_id exists and whose key_points come from the catalog."""
    catalog_map = {
        kp["kp_id"]: set(kp["key_points"])
        for kp in catalog.get("knowledge_points", [])
    }
    kept, problems = [], []
    for q in questions:
        kp_id = q.get("kp_id")
        if kp_id not in catalog_map:
            problems.append(f"unknown kp_id: {kp_id}")
            continue
        q_points = q.get("key_points", [])
        bad = [p for p in q_points if p not in catalog_map[kp_id]]
        if bad:
            problems.append(f"{kp_id}: key_points not in catalog: {bad}")
            continue
        if not q_points:
            problems.append(f"{kp_id}: empty key_points")
            continue
        kept.append(q)
    return kept, problems


# ── Rule-based grading ──────────────────────────────────────────────

_STOP = set("的了是在和与也都就")
_NORMALIZE_TABLE = str.maketrans("", "", "，。！？、；：,.!?;: \n\t")

# Small synonym table for common abbreviations
_SYNONYMS: dict[str, str] = {
    "co2": "二氧化碳",
    "co₂": "二氧化碳",
    "h2o": "水",
    "h₂o": "水",
    "atp": "atp",
}


def _normalize(text: str) -> str:
    text = re.sub(r"\s+", "", str(text)).translate(_NORMALIZE_TABLE).lower()
    for abbr, full in _SYNONYMS.items():
        text = text.replace(abbr, full)
    return "".join(ch for ch in text if ch not in _STOP)


def grade_answer(
    answer_text: str,
    key_points: list[str],
    *,
    pass_rate: float = 0.6,
) -> dict[str, Any]:
    """Rule-based grading: a point is hit if its normalized form appears in the answer."""
    norm_answer = _normalize(answer_text)
    hit, missed = [], []
    for point in key_points:
        if _normalize(point) in norm_answer:
            hit.append(point)
        else:
            missed.append(point)
    total = len(key_points)
    coverage = len(hit) / total if total else 0.0
    correct = coverage >= pass_rate and len(missed) <= max(1, total // 2)
    return {
        "correct": correct,
        "coverage": round(coverage, 3),
        "hit_points": hit,
        "missed_points": missed,
    }


# ── Apply answer to learner state ────────────────────────────────────

def apply_answer(
    kp_states: dict[str, KnowledgePointState],
    question: dict,
    grade: dict,
    bkt: BayesianKnowledgeTracing,
    now: float,
) -> dict[str, Any]:
    """Update the knowledge point state from one graded answer."""
    kp_id = question["kp_id"]
    st = kp_states.setdefault(kp_id, KnowledgePointState())
    skill = bkt.skill(kp_id, prior=st.mastery)
    event = skill.update(correct=grade["correct"])

    st.mastery = round(skill.probability_known, 6)
    st.observations += 1
    st.correct += int(grade["correct"])
    for point in grade["hit_points"]:
        if point not in st.mastered_points:
            st.mastered_points.append(point)
    # Remove points that were missed before but are now hit
    st.missed_points = [
        p for p in st.missed_points if p not in grade["hit_points"]
    ]
    for point in grade["missed_points"]:
        if point not in st.missed_points:
            st.missed_points.append(point)
    if grade["correct"]:
        st.last_confirmed_at = now

    st.history.append({
        "question_id": question.get("question_id", uuid.uuid4().hex[:12]),
        "correct": grade["correct"],
        "coverage": grade["coverage"],
        "missed_points": grade["missed_points"],
        "mastery_before": round(event.get("before", 0), 6),
        "mastery_after": round(event.get("after_learn", 0), 6),
        "at": now,
    })
    return event
