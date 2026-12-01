"""Memory benchmark: adaptive vs fixed-interval retention scheduling.

Simulates N learners with known Ebbinghaus forgetting curves, compares:
- Fixed interval (every 5 turns)
- Adaptive SM-2 style (interval derived from BKT mastery)

Metrics: review count, day-30 retention, wasted reviews on mastered concepts.
"""

from __future__ import annotations

import math
import random
import statistics
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .education import atomic_write_json
from .pedagogy import AdaptiveRetentionScheduler


def ebbinghaus_retention(mastery: float, days_elapsed: float, half_life: float = 30.0) -> float:
    """R(t) = m0 * 0.5^(t/h) — standard forgetting curve."""
    return mastery * (0.5 ** (days_elapsed / max(0.1, half_life)))


@dataclass
class MemorySimResult:
    learner_id: str
    arm: str
    total_reviews: int
    wasted_reviews: int  # reviews when mastery already >= 0.80
    final_mastery_day30: float
    reached_target: bool


@dataclass
class MemoryBenchmarkReport:
    total_learners: int = 0
    fixed_results: list[MemorySimResult] = field(default_factory=list)
    adaptive_results: list[MemorySimResult] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def run_memory_benchmark(
    *,
    n_learners: int = 200,
    initial_mastery_range: tuple[float, float] = (0.30, 0.80),
    learn_rate_range: tuple[float, float] = (0.10, 0.30),
    half_life_days: float = 30.0,
    simulation_days: int = 30,
    target_mastery: float = 0.80,
    seed: int = 42,
) -> MemoryBenchmarkReport:
    """Compare fixed 5-turn interval vs adaptive scheduling."""
    rng = random.Random(seed)
    fixed_results: list[MemorySimResult] = []
    adaptive_results: list[MemorySimResult] = []

    turns_per_day = 2  # assume 2 learning turns per day
    total_turns = simulation_days * turns_per_day
    fixed_interval = 5

    for i in range(n_learners):
        learner_id = f"learner-{i:04d}"
        initial = rng.uniform(*initial_mastery_range)
        learn_rate = rng.uniform(*learn_rate_range)
        det_seed = zlib.crc32(learner_id.encode()) % (2**32)

        # === Fixed arm ===
        rng_fixed = random.Random(det_seed)
        mastery = initial
        reviews = 0
        wasted = 0
        last_review_day = 0.0
        stability = half_life_days  # effective half-life grows with each review
        for turn in range(1, total_turns + 1):
            day = turn / turns_per_day
            elapsed = day - last_review_day
            mastery = initial * (0.5 ** (elapsed / max(0.1, stability)))
            # Natural learning (small passive gain)
            mastery = min(1.0, mastery + 0.005)
            if turn % fixed_interval == 0:
                reviews += 1
                if mastery >= target_mastery:
                    wasted += 1
                # Review resets the clock and increases stability
                mastery = min(1.0, mastery + learn_rate * rng_fixed.random())
                last_review_day = day
                stability = min(stability + 5.0, 180.0)  # stability grows

        final_fixed = mastery
        fixed_results.append(MemorySimResult(
            learner_id=learner_id, arm="fixed", total_reviews=reviews,
            wasted_reviews=wasted, final_mastery_day30=round(final_fixed, 4),
            reached_target=final_fixed >= target_mastery,
        ))

        # === Adaptive arm ===
        rng_adaptive = random.Random(det_seed + 1)
        sched = AdaptiveRetentionScheduler(base_interval=5, max_interval=30)
        mastery = initial
        reviews = 0
        wasted = 0
        concept = "test"
        last_review_day = 0.0
        stability = half_life_days
        sched.schedule_concept(concept, at_turn=0, initial_mastery=mastery)
        turn = 0
        while turn < total_turns:
            turn += 1
            day = turn / turns_per_day
            elapsed = day - last_review_day
            mastery = initial * (0.5 ** (elapsed / max(0.1, stability)))
            mastery = min(1.0, mastery + 0.005)

            if sched.due(concept, current_turn=turn):
                reviews += 1
                if mastery >= target_mastery:
                    wasted += 1
                mastery = min(1.0, mastery + learn_rate * rng_adaptive.random())
                sched.record(
                    concept, correct=mastery >= 0.5, transferred=mastery >= target_mastery,
                    mastery=mastery, current_turn=turn,
                )
                last_review_day = day
                stability = min(stability + 5.0, 180.0)

        final_adaptive = mastery
        adaptive_results.append(MemorySimResult(
            learner_id=learner_id, arm="adaptive", total_reviews=reviews,
            wasted_reviews=wasted, final_mastery_day30=round(final_adaptive, 4),
            reached_target=final_adaptive >= target_mastery,
        ))

    def _summary(rows: list[MemorySimResult]) -> dict[str, Any]:
        n = len(rows)
        avg_reviews = statistics.mean(r.total_reviews for r in rows)
        avg_mastery = statistics.mean(r.final_mastery_day30 for r in rows)
        return {
            "count": n,
            "avg_reviews": round(avg_reviews, 2),
            "avg_wasted": round(statistics.mean(r.wasted_reviews for r in rows), 2),
            "avg_day30_mastery": round(avg_mastery, 4),
            "reached_target_rate": round(sum(r.reached_target for r in rows) / n, 4) if n else 0,
            "efficiency": round(avg_mastery / max(avg_reviews, 0.01), 4),
        }

    fixed_summary = _summary(fixed_results)
    adaptive_summary = _summary(adaptive_results)
    review_reduction = (
        (fixed_summary["avg_reviews"] - adaptive_summary["avg_reviews"])
        / fixed_summary["avg_reviews"] * 100
        if fixed_summary["avg_reviews"] > 0 else 0
    )

    return MemoryBenchmarkReport(
        total_learners=n_learners,
        fixed_results=fixed_results,
        adaptive_results=adaptive_results,
        summary={
            "fixed": fixed_summary,
            "adaptive": adaptive_summary,
            "delta": {
                "review_reduction_pct": round(review_reduction, 1),
                "mastery_delta": round(
                    adaptive_summary["avg_day30_mastery"] - fixed_summary["avg_day30_mastery"], 4
                ),
                "mastery_retention_pct": round(
                    adaptive_summary["avg_day30_mastery"] / max(fixed_summary["avg_day30_mastery"], 0.001) * 100, 1
                ),
                "target_rate_delta": round(
                    adaptive_summary["reached_target_rate"] - fixed_summary["reached_target_rate"], 4
                ),
            },
        },
    )
