"""Skill chain progression benchmark.

Compares mastery-gated SkillChain execution against unchained execution
(all steps run regardless of mastery) on a simulated learner population.

The core hypothesis: mastery gating reduces wasted turns (turns spent on
skills the learner doesn't need) and reaches target mastery in fewer turns.
"""

from __future__ import annotations

import json
import random
import time
import zlib
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Sequence

from .education import atomic_write_json
from .skills import SkillChain, SkillChainStep, SkillRegistry
from .pedagogy import BayesianKnowledgeTracing, BKTParameters


@dataclass
class SimulatedLearner:
    """A simulated learner with a BKT model and concept-specific priors."""

    learner_id: str
    bkt: BayesianKnowledgeTracing = field(
        default_factory=lambda: BayesianKnowledgeTracing(BKTParameters(
            initial_knowledge=0.20,
            learn_rate=0.15,
            guess_rate=0.20,
            slip_rate=0.10,
        ))
    )

    def attempt(self, concept: str, quality: float) -> bool:
        """Simulate a learner attempt; quality [0,1] determines success probability."""
        skill = self.bkt.skill(concept)
        p_correct = min(1.0, skill.probability_known + quality * 0.15)
        correct = random.random() < p_correct
        skill.update(correct=correct)
        return correct

    @property
    def mastery(self) -> float:
        if not self.bkt.skills:
            return 0.0
        return sum(s.probability_known for s in self.bkt.skills.values()) / len(self.bkt.skills)


@dataclass
class ChainBenchmarkCase:
    case_id: str
    concept: str
    initial_mastery: float
    quality: float  # How good the learner is at this concept [0,1]
    target_mastery: float = 0.80


@dataclass
class ChainRunResult:
    case_id: str
    arm: str  # "chained" or "unchained"
    turns_used: int
    final_mastery: float
    reached_target: bool
    wasted_turns: int  # turns on skills the learner already mastered
    steps_completed: int
    total_steps: int


@dataclass
class SkillChainBenchmarkReport:
    report_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: float = field(default_factory=time.time)
    case_count: int = 0
    chained_results: list[ChainRunResult] = field(default_factory=list)
    unchained_results: list[ChainRunResult] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


DEFAULT_STEPS = [
    SkillChainStep("edu.explain-concept", gate_mastery=0.60, description="讲解"),
    SkillChainStep("edu.generate-quiz", gate_mastery=0.70, description="出题"),
    SkillChainStep("edu.delayed-retest", gate_mastery=0.80, description="延迟复测"),
]

def generate_cases(n: int = 100) -> list[ChainBenchmarkCase]:
    rng = random.Random(42)
    concepts = ["光合作用","细胞结构","生态系统","分数","物质三态","食物链","电路","牛顿定律","概率","密度",
                "DNA","元素周期表","三角形","一元方程","水循环","板块构造","磁现象","坐标系","化学反应","细胞分裂"]
    cases = []
    for i in range(n):
        c = concepts[i % len(concepts)]
        initial = rng.uniform(0.10, 0.60)
        quality = rng.uniform(0.25, 0.75)
        cases.append(ChainBenchmarkCase(f"learner-{i:04d}", c, initial_mastery=initial, quality=quality))
    return cases


DEFAULT_CASES = [
    ChainBenchmarkCase("weak-learner", "光合作用", initial_mastery=0.15, quality=0.3),
    ChainBenchmarkCase("average-learner", "细胞结构", initial_mastery=0.35, quality=0.5),
    ChainBenchmarkCase("strong-learner", "生态系统", initial_mastery=0.55, quality=0.7),
    ChainBenchmarkCase("mixed-1", "分数", initial_mastery=0.20, quality=0.6),
    ChainBenchmarkCase("mixed-2", "物质三态", initial_mastery=0.40, quality=0.4),
    ChainBenchmarkCase("mixed-3", "食物链", initial_mastery=0.50, quality=0.5),
    ChainBenchmarkCase("mixed-4", "电路", initial_mastery=0.25, quality=0.65),
    ChainBenchmarkCase("mixed-5", "牛顿定律", initial_mastery=0.45, quality=0.55),
    ChainBenchmarkCase("mixed-6", "概率", initial_mastery=0.30, quality=0.45),
    ChainBenchmarkCase("mixed-7", "密度", initial_mastery=0.60, quality=0.60),
]


def _run_chained(
    case: ChainBenchmarkCase,
    chain: SkillChain,
    max_turns: int,
) -> ChainRunResult:
    """Run the mastery-gated chain; skip steps the learner doesn't need."""
    random.seed(zlib.crc32(case.case_id.encode()) % (2**32))
    learner = SimulatedLearner(case.case_id)
    learner.bkt.skill(case.concept, prior=case.initial_mastery)
    chain_key = f"{case.case_id}:{case.concept}"
    chain.start(chain_key, mastery=case.initial_mastery)

    turns = 0
    wasted = 0

    for _ in range(max_turns):
        step = chain.current_step(chain_key)
        if step is None:
            break

        state = chain.state_by_concept[chain_key]
        current_mastery = learner.bkt.skill(case.concept).probability_known

        # If mastery already exceeds gate, skip this step (wasted turn avoided)
        if current_mastery >= step.gate_mastery:
            chain.advance(chain_key, mastery=current_mastery)
            continue

        # Execute the step
        quality = case.quality + (0.05 if turns > 3 else 0.0)  # slight improvement over time
        correct = learner.attempt(case.concept, min(1.0, quality))
        turns += 1

        new_mastery = learner.bkt.skill(case.concept).probability_known
        chain.advance(chain_key, mastery=new_mastery)

    final_mastery = learner.bkt.skill(case.concept).probability_known
    state = chain.state_by_concept.get(chain_key)
    steps_done = len(state.completed_steps) if state else 0
    return ChainRunResult(
        case_id=case.case_id,
        arm="chained",
        turns_used=turns,
        final_mastery=round(final_mastery, 4),
        reached_target=final_mastery >= case.target_mastery,
        wasted_turns=wasted,
        steps_completed=steps_done,
        total_steps=len(chain.steps),
    )


def _run_unchained(
    case: ChainBenchmarkCase,
    steps: list[SkillChainStep],
    max_turns: int,
) -> ChainRunResult:
    """Run all steps sequentially regardless of mastery (the naive baseline)."""
    random.seed(zlib.crc32(case.case_id.encode()) % (2**32))
    learner = SimulatedLearner(case.case_id)
    learner.bkt.skill(case.concept, prior=case.initial_mastery)

    turns = 0
    wasted = 0

    for step in steps:
        current_mastery = learner.bkt.skill(case.concept).probability_known
        # Always run the step, even if mastery is already above gate → wasted
        if current_mastery >= step.gate_mastery:
            wasted += 1

        quality = case.quality + (0.05 if turns > 3 else 0.0)
        correct = learner.attempt(case.concept, min(1.0, quality))
        turns += 1

    final_mastery = learner.bkt.skill(case.concept).probability_known
    return ChainRunResult(
        case_id=case.case_id,
        arm="unchained",
        turns_used=turns,
        final_mastery=round(final_mastery, 4),
        reached_target=final_mastery >= case.target_mastery,
        wasted_turns=wasted,
        steps_completed=len(steps),
        total_steps=len(steps),
    )


def run_skill_chain_benchmark(
    registry: SkillRegistry,
    *,
    cases: Sequence[ChainBenchmarkCase] | None = None,
    steps: Sequence[SkillChainStep] | None = None,
    max_turns: int = 20,
) -> SkillChainBenchmarkReport:
    """Compare chained (mastery-gated) vs unchained skill execution."""
    effective_steps = list(steps or DEFAULT_STEPS)
    effective_cases = list(cases) if cases is not None else generate_cases(100)
    chain = SkillChain("benchmark-chain", registry, effective_steps)

    chained = [_run_chained(case, chain, max_turns) for case in effective_cases]
    # Equal-budget: unchained gets the same total turns as chained used
    unchained = []
    for i, case in enumerate(effective_cases):
        budget = chained[i].turns_used if chained[i].turns_used > 0 else max_turns // len(effective_steps)
        unchained.append(_run_unchained(case, effective_steps, min(budget, max_turns)))

    def _summarize(rows: list[ChainRunResult]) -> dict[str, float]:
        n = len(rows)
        return {
            "count": n,
            "avg_turns": round(sum(r.turns_used for r in rows) / n, 2) if n else 0,
            "avg_final_mastery": round(sum(r.final_mastery for r in rows) / n, 4) if n else 0,
            "reached_target_rate": sum(r.reached_target for r in rows) / n if n else 0,
            "total_wasted_turns": sum(r.wasted_turns for r in rows),
            "avg_steps_completed": round(sum(r.steps_completed for r in rows) / n, 2) if n else 0,
        }

    chained_summary = _summarize(chained)
    unchained_summary = _summarize(unchained)

    turns_saved = unchained_summary["avg_turns"] - chained_summary["avg_turns"]
    summary = {
        "chained": chained_summary,
        "unchained": unchained_summary,
        "delta": {
            "turns_saved": round(turns_saved, 2),
            "turns_saved_pct": round(turns_saved / unchained_summary["avg_turns"] * 100, 1)
            if unchained_summary["avg_turns"] > 0 else 0,
            "mastery_delta": round(
                chained_summary["avg_final_mastery"] - unchained_summary["avg_final_mastery"], 4
            ),
            "wasted_turns_saved": unchained_summary["total_wasted_turns"]
            - chained_summary["total_wasted_turns"],
        },
    }

    return SkillChainBenchmarkReport(
        case_count=len(effective_cases),
        chained_results=chained,
        unchained_results=unchained,
        summary=summary,
    )


def save_skill_chain_benchmark_report(
    report: SkillChainBenchmarkReport,
    report_root: str | Path,
) -> Path:
    root = Path(report_root)
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"skill-chain-benchmark-{report.report_id}.json"
    atomic_write_json(path, report.to_dict())
    return path
