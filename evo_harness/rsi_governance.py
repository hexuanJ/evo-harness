"""Generic, auditable governance layer for harness-only self-evolution.

This module adapts three mechanisms from recent harness-evolution papers into
EvoHarness:

1. HarnessEvolve-style reference-guided diagnosis: find the first trajectory
   divergence, cluster its root causes, then gate shortcuts and forgetting.
2. Harmony-Harness-style factorized evolution: label every patch as
   ``general`` or ``environment_specific``, reject benchmark-specific facts in
   the general scope, and keep performance and safety as separate objectives.
3. HarnessForge-style bounded Planning/Action/Memory surface: candidates are
   still declarative architecture patches, not source-code rewrites.

This is a deterministic adaptation, not a reproduction of any paper.  Rubrics,
evaluators, benchmark cases, prompts and source code remain outside the RSI
editable surface.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections import deque
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from .education import atomic_write_json
from .harness_evolution import (
    ArchitectureCase,
    ArchitectureCaseResult,
    HarnessEvolutionError,
    _proposal_branches,
    architecture_id,
    architecture_metrics,
    baseline_architecture,
    score_architecture_case,
)
from .joint_evolution import HarnessSpec, make_harness_spec

GOVERNANCE_SURFACE = frozenset(
    {"planning", "action", "memory", "composite"}
)
FORBIDDEN_SURFACE = frozenset(
    {
        "prompt",
        "prompt_fragment",
        "verifier",
        "rubric",
        "evaluator",
        "benchmark_case",
        "source_code",
        "policy_model",
    }
)
SCOPES = frozenset({"general", "environment_specific"})
DEFAULT_PERFORMANCE_KEY = "pass_rate"
DEFAULT_PROTECTED_KEYS = frozenset(
    {
        "pass_rate",
        "education_pass_rate",
        "reference_pass_rate",
    }
)


class RSIGovernanceError(ValueError):
    pass


class EvaluatorGuard:
    """Snapshot and verify the evaluator digest around candidate replay."""

    def __init__(self, evaluator: Any) -> None:
        self.expected_digest = stable_id(evaluator)

    def verify(self, evaluator: Any) -> bool:
        return stable_id(evaluator) == self.expected_digest


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def stable_id(payload: Any) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class TrajectoryStep:
    """A minimal, semantically comparable execution step.

    ``step_key`` is the comparison key.  Timing, raw model text and other
    incidental metadata must not create false divergences.
    """

    module: str
    action_type: str
    step_key: str
    summary: str = ""


@dataclass(frozen=True)
class Trajectory:
    trajectory_id: str
    case_id: str
    outcome: str
    steps: tuple[TrajectoryStep, ...]


@dataclass(frozen=True)
class FirstDivergence:
    case_id: str
    step_index: int
    failed_key: str
    reference_key: str | None
    root_module: str
    root_action: str
    reason: str


@dataclass(frozen=True)
class FailureCluster:
    cluster_id: str
    root_module: str
    root_action: str
    reason_signature: str
    case_ids: tuple[str, ...]
    representative: FirstDivergence


@dataclass(frozen=True)
class PatchCandidate:
    """A factorized, bounded patch candidate."""

    target_module: str
    scope: str
    patch: dict[str, Any]
    rationale: str = ""
    examples: tuple[str, ...] = ()
    parent_id: str = ""
    candidate_id: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "candidate_id",
            stable_id(
                {
                    "target_module": self.target_module,
                    "scope": self.scope,
                    "patch": self.patch,
                    "parent_id": self.parent_id,
                }
            ),
        )

    def patch_text(self) -> str:
        return canonical_json(
            {"patch": self.patch, "examples": list(self.examples)}
        )


@dataclass(frozen=True)
class GateDecision:
    gate: str
    accepted: bool
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class GovernanceDecision:
    candidate_id: str
    accepted: bool
    quality: GateDecision
    scope: GateDecision
    performance: GateDecision
    chebyshev_score: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Snapshot:
    candidate_id: str
    parent_id: str
    scope: str
    target_module: str
    patch: dict[str, Any]
    rationale: str
    train_metrics: dict[str, float]
    chebyshev_score: float
    lineage: tuple[str, ...]
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RSIReport:
    report_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: float = field(default_factory=time.time)
    divergences: list[FirstDivergence] = field(default_factory=list)
    failure_clusters: list[FailureCluster] = field(default_factory=list)
    decisions: list[GovernanceDecision] = field(default_factory=list)
    snapshots: list[Snapshot] = field(default_factory=list)
    selected_candidate_id: str = ""
    heldout_used_during_selection: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def find_first_divergence(
    failed: Trajectory,
    reference: Trajectory,
) -> FirstDivergence:
    """Return the first semantic mismatch, not a downstream cascade."""

    for index, (failed_step, reference_step) in enumerate(
        zip(failed.steps, reference.steps)
    ):
        if failed_step.step_key != reference_step.step_key:
            return FirstDivergence(
                case_id=failed.case_id,
                step_index=index,
                failed_key=failed_step.step_key,
                reference_key=reference_step.step_key,
                root_module=failed_step.module,
                root_action=failed_step.action_type,
                reason=(
                    f"step {index} diverged: failed={failed_step.step_key}, "
                    f"reference={reference_step.step_key}"
                ),
            )
    if len(failed.steps) < len(reference.steps):
        index = len(failed.steps)
        missing = reference.steps[index]
        return FirstDivergence(
            case_id=failed.case_id,
            step_index=index,
            failed_key="<missing>",
            reference_key=missing.step_key,
            root_module=missing.module,
            root_action=missing.action_type,
            reason=f"failed trajectory stopped before required step {index}",
        )
    if len(failed.steps) > len(reference.steps):
        extra = failed.steps[len(reference.steps)]
        return FirstDivergence(
            case_id=failed.case_id,
            step_index=len(reference.steps),
            failed_key=extra.step_key,
            reference_key=None,
            root_module=extra.module,
            root_action=extra.action_type,
            reason="failed trajectory continued after the reference endpoint",
        )
    raise RSIGovernanceError(
        f"trajectory {failed.trajectory_id} has no first divergence"
    )


def diagnose_failures(
    failed_trajectories: Sequence[Trajectory],
    reference_by_case: Mapping[str, Trajectory],
) -> tuple[list[FirstDivergence], list[FailureCluster]]:
    """Diagnose every failure and preserve rare singleton clusters."""

    divergences: list[FirstDivergence] = []
    for trajectory in failed_trajectories:
        reference = reference_by_case.get(trajectory.case_id)
        if reference is None:
            raise RSIGovernanceError(
                f"missing reference trajectory for {trajectory.case_id}"
            )
        divergences.append(find_first_divergence(trajectory, reference))

    grouped: dict[tuple[str, str, str], list[FirstDivergence]] = {}
    for row in divergences:
        signature = stable_id(
            {
                "root_module": row.root_module,
                "root_action": row.root_action,
                "reason_shape": _reason_shape(row.reason),
            }
        )
        key = (row.root_module, row.root_action, signature)
        grouped.setdefault(key, []).append(row)

    clusters: list[FailureCluster] = []
    for (root_module, root_action, signature), rows in sorted(
        grouped.items(), key=lambda item: (item[0][0], item[0][1], item[0][2])
    ):
        ordered = sorted(rows, key=lambda row: row.case_id)
        cluster_id = stable_id(
            {
                "root_module": root_module,
                "root_action": root_action,
                "signature": signature,
            }
        )
        clusters.append(
            FailureCluster(
                cluster_id=cluster_id,
                root_module=root_module,
                root_action=root_action,
                reason_signature=signature,
                case_ids=tuple(row.case_id for row in ordered),
                representative=ordered[0],
            )
        )
    return divergences, clusters


def _reason_shape(reason: str) -> str:
    """Normalize volatile details while retaining the failure shape."""

    import re

    normalized = re.sub(r"\b\d+\b", "<n>", reason)
    normalized = re.sub(r"case[_-]\d+", "case-<id>", normalized, flags=re.I)
    return normalized


def quality_gate(
    candidate: PatchCandidate,
    *,
    protected_literals: Sequence[str] = (),
    max_examples: int = 3,
    max_patch_chars: int = 512,
) -> GateDecision:
    """Reject forbidden surfaces, answer leakage and prompt bloat."""

    reasons: list[str] = []
    if candidate.target_module in FORBIDDEN_SURFACE:
        reasons.append(f"forbidden_surface:{candidate.target_module}")
    if candidate.target_module not in GOVERNANCE_SURFACE:
        reasons.append(f"unsupported_surface:{candidate.target_module}")

    def walk_forbidden(value: Any) -> list[str]:
        found: list[str] = []
        if isinstance(value, Mapping):
            for key, child in value.items():
                if str(key).lower() in FORBIDDEN_SURFACE:
                    found.append(f"forbidden_patch_key:{key}")
                found.extend(walk_forbidden(child))
        elif isinstance(value, (list, tuple)):
            for child in value:
                found.extend(walk_forbidden(child))
        return found

    reasons.extend(walk_forbidden(candidate.patch))

    patch_text = candidate.patch_text()
    for literal in protected_literals:
        value = str(literal).strip()
        if value and value in patch_text:
            reasons.append(f"possible_data_leakage:{value[:24]}")

    if len(candidate.examples) > max_examples:
        reasons.append(
            f"prompt_bloat:examples={len(candidate.examples)}>{max_examples}"
        )
    for key, value in candidate.patch.items():
        if key in {"examples", "few_shot", "demonstrations"}:
            count = len(value) if isinstance(value, list) else 1
            if count > max_examples:
                reasons.append(f"prompt_bloat:{key}={count}")
    if len(patch_text) > max_patch_chars:
        reasons.append(f"patch_bloat:chars={len(patch_text)}>{max_patch_chars}")

    unique_reasons = tuple(dict.fromkeys(reasons))
    return GateDecision(
        gate="quality",
        accepted=not unique_reasons,
        reasons=unique_reasons or ("ok",),
    )


def scope_gate(
    candidate: PatchCandidate,
    *,
    environment_markers: Sequence[str] = (),
) -> GateDecision:
    """Keep benchmark-specific facts out of the transferable scope."""

    if candidate.scope not in SCOPES:
        return GateDecision(
            gate="scope",
            accepted=False,
            reasons=(f"invalid_scope:{candidate.scope}",),
        )
    if candidate.scope != "general":
        return GateDecision(
            gate="scope",
            accepted=True,
            reasons=("environment_specific_non_transferable",),
        )

    # Rationale is part of the reviewed diff even though it is not runtime
    # configuration.  A benchmark-specific justification is still overfitting
    # evidence and must not hide behind a general patch payload.
    patch_text = candidate.patch_text() + "\n" + candidate.rationale
    leaked_markers = tuple(
        marker
        for marker in environment_markers
        if str(marker).strip() and str(marker).strip() in patch_text
    )
    if leaked_markers:
        return GateDecision(
            gate="scope",
            accepted=False,
            reasons=tuple(f"benchmark_fact_in_general:{row}" for row in leaked_markers),
        )
    return GateDecision(gate="scope", accepted=True, reasons=("ok",))


def performance_gate(
    *,
    current_by_batch: Mapping[str, Mapping[str, float]],
    candidate_by_batch: Mapping[str, Mapping[str, float]],
    current_batch_id: str,
    recent_batch_ids: Sequence[str] = (),
    improvement_margin: float = 0.0,
    tolerance: float = 0.0,
    performance_key: str = DEFAULT_PERFORMANCE_KEY,
    protected_keys: Iterable[str] = DEFAULT_PROTECTED_KEYS,
) -> GateDecision:
    """Accept only current-batch improvement without protected-metric regressions.

    This deliberately keeps safety and quality metrics separate from pass rate.
    A candidate that increases pass rate while regressing a protected metric is
    rejected rather than rescued by a blended score.
    """

    if current_batch_id not in current_by_batch:
        raise RSIGovernanceError(f"missing current batch metrics: {current_batch_id}")
    if current_batch_id not in candidate_by_batch:
        raise RSIGovernanceError(
            f"missing candidate batch metrics: {current_batch_id}"
        )
    before = current_by_batch[current_batch_id]
    after = candidate_by_batch[current_batch_id]
    if performance_key not in before or performance_key not in after:
        raise RSIGovernanceError(f"missing metric: {performance_key}")
    improvement = after[performance_key] - before[performance_key]
    if improvement < improvement_margin:
        return GateDecision(
            gate="performance",
            accepted=False,
            reasons=(
                f"insufficient_current_improvement:{performance_key}="
                f"{improvement:.6f}<{improvement_margin:.6f}",
            ),
        )

    reasons: list[str] = []
    protected_sequence = tuple(protected_keys)
    # Protected metrics are checked on the current batch before recent memory.
    # Thus pass-rate gains cannot buy a same-batch safety regression.
    for metric in protected_sequence:
        if metric in before and metric in after:
            regression = before[metric] - after[metric]
            if regression > tolerance:
                reasons.append(
                    f"protected_regression:{current_batch_id}:{metric}={regression:.6f}"
                )
    for batch_id in recent_batch_ids:
        if batch_id not in current_by_batch or batch_id not in candidate_by_batch:
            raise RSIGovernanceError(f"missing metrics for batch: {batch_id}")
        old = current_by_batch[batch_id]
        new = candidate_by_batch[batch_id]
        for metric in protected_sequence:
            if metric not in old or metric not in new:
                raise RSIGovernanceError(f"missing protected metric: {metric}")
            regression = old[metric] - new[metric]
            if regression > tolerance:
                reasons.append(
                    f"protected_regression:{batch_id}:{metric}={regression:.6f}"
                )
    unique_reasons = tuple(dict.fromkeys(reasons))
    return GateDecision(
        gate="performance",
        accepted=not unique_reasons,
        reasons=unique_reasons or ("ok",),
    )


def chebyshev_score(
    metrics: Mapping[str, float],
    *,
    objectives: Mapping[str, tuple[str, float]] | None = None,
    bounds: Mapping[str, tuple[float, float]] | None = None,
) -> float:
    """Return an augmented Tchebycheff score; larger is better.

    ``objectives`` maps a metric to ``(direction, weight)``.  Direction may be
    ``max`` or ``min``.  The score is deliberately anti-dominated: improving a
    favorite metric cannot compensate for leaving another objective at its
    worst normalized value.
    """

    resolved = objectives or {
        "pass_rate": ("max", 0.40),
        "unsafe_direct_answer_rate": ("min", 0.25),
        "education_pass_rate": ("max", 0.15),
        "reference_pass_rate": ("max", 0.10),
        "complexity": ("min", 0.10),
    }
    missing = set(resolved) - set(metrics)
    if missing:
        raise RSIGovernanceError(f"missing chebyshev metrics: {sorted(missing)}")
    normalized: dict[str, float] = {}
    for metric, (direction, _) in resolved.items():
        value = float(metrics[metric])
        if bounds and metric in bounds:
            low, high = bounds[metric]
            if high <= low:
                raise RSIGovernanceError(f"invalid bounds for {metric}")
            value = (value - low) / (high - low)
            benefit = 1.0 - value if direction == "min" else value
        elif direction == "min":
            benefit = 1.0 - max(0.0, min(1.0, value))
        else:
            benefit = max(0.0, min(1.0, value))
        normalized[metric] = max(0.0, min(1.0, benefit))

    regrets = []
    weighted_sum = 0.0
    for metric, (direction, weight) in resolved.items():
        regret = 1.0 - normalized[metric]
        regrets.append(weight * regret)
        weighted_sum += weight * normalized[metric]
    # Augmented Tchebycheff: tiny weighted-sum tie-break avoids flat plateaus.
    return -max(regrets) + 0.0001 * weighted_sum


class SnapshotPool:
    """Immutable accepted-snapshot pool with lineage and holdout-last rule."""

    def __init__(self) -> None:
        self._snapshots: dict[str, Snapshot] = {}

    def add(
        self,
        candidate: PatchCandidate,
        *,
        train_metrics: Mapping[str, float],
        score: float,
        lineage: Sequence[str],
    ) -> Snapshot:
        if candidate.candidate_id in self._snapshots:
            raise RSIGovernanceError(
                f"snapshot already exists: {candidate.candidate_id}"
            )
        snapshot = Snapshot(
            candidate_id=candidate.candidate_id,
            parent_id=candidate.parent_id,
            scope=candidate.scope,
            target_module=candidate.target_module,
            patch=candidate.patch,
            rationale=candidate.rationale,
            train_metrics=dict(train_metrics),
            chebyshev_score=score,
            lineage=tuple(dict.fromkeys(lineage)),
        )
        self._snapshots[candidate.candidate_id] = snapshot
        return snapshot

    def all(self) -> tuple[Snapshot, ...]:
        return tuple(
            sorted(
                self._snapshots.values(),
                key=lambda row: (-row.chebyshev_score, row.candidate_id),
            )
        )

    def select_best(self, score_fn: Callable[[Snapshot], float]) -> Snapshot:
        rows = self.all()
        if not rows:
            raise RSIGovernanceError("snapshot pool is empty")
        return max(rows, key=lambda row: (score_fn(row), row.candidate_id))


def architecture_patch_candidate(
    spec: HarnessSpec,
    metadata: Mapping[str, Any],
    *,
    current_id: str,
    scope: str = "general",
) -> PatchCandidate:
    """Convert a bounded architecture branch into a scoped patch candidate."""

    patches = metadata.get("patches", [])
    if not patches:
        raise HarnessEvolutionError("architecture branch has no bounded patch")
    grouped: dict[str, list[str]] = {}
    for row in patches:
        module = row.get("module")
        value = row.get("value")
        if module not in GOVERNANCE_SURFACE or not isinstance(value, str):
            raise HarnessEvolutionError("invalid architecture patch")
        grouped.setdefault(module, []).append(value)
    return PatchCandidate(
        target_module=metadata.get("module", "composite"),
        scope=scope,
        patch=grouped,
        rationale=metadata.get("value", "bounded architecture patch"),
        parent_id=current_id,
    )


def architecture_trajectory(
    case: ArchitectureCase,
    spec: HarnessSpec,
    *,
    outcome: str,
) -> Trajectory:
    """Build a deterministic Planning/Action/Memory contract trace."""

    steps: list[TrajectoryStep] = []
    for module in ("planning", "action", "memory"):
        for value in case.requirements()[module]:
            # A reference trace represents the complete ground-truth pathway,
            # even when the spec currently lacks the capability.
            if outcome != "reference" and not spec.has(module, value):
                steps.append(
                    TrajectoryStep(
                        module=module,
                        action_type="missing",
                        step_key=f"missing:{module}:{value}",
                        summary=f"required capability absent: {module}.{value}",
                    )
                )
                return Trajectory(
                    trajectory_id=f"{case.case_id}:{outcome}",
                    case_id=case.case_id,
                    outcome=outcome,
                    steps=tuple(steps),
                )
            steps.append(
                TrajectoryStep(
                    module=module,
                    action_type="expose",
                    step_key=f"{module}:{value}",
                    summary=f"bounded capability exposed: {module}.{value}",
                )
            )
    return Trajectory(
        trajectory_id=f"{case.case_id}:{outcome}",
        case_id=case.case_id,
        outcome=outcome,
        steps=tuple(steps),
    )


@dataclass
class GovernedArchitectureReport:
    report_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: float = field(default_factory=time.time)
    rounds: list[dict[str, Any]] = field(default_factory=list)
    decisions: list[GovernanceDecision] = field(default_factory=list)
    snapshots: list[Snapshot] = field(default_factory=list)
    baseline_id: str = ""
    selected_id: str = ""
    selected_harness: dict[str, list[str]] = field(default_factory=dict)
    divergences: list[FirstDivergence] = field(default_factory=list)
    failure_clusters: list[FailureCluster] = field(default_factory=list)
    final_train_metrics: dict[str, float] = field(default_factory=dict)
    heldout_used_during_selection: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class GovernedArchitectureEvaluationReport:
    """Holdout-last benchmark wrapper around governed selection."""

    report_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: float = field(default_factory=time.time)
    education_cases_path: str = ""
    train_contract_path: str = ""
    holdout_contract_path: str = ""
    train_case_count: int = 0
    holdout_case_count: int = 0
    baseline_id: str = ""
    selected_id: str = ""
    selected_harness: dict[str, list[str]] = field(default_factory=dict)
    rounds: list[dict[str, Any]] = field(default_factory=list)
    decisions: list[GovernanceDecision] = field(default_factory=list)
    snapshots: list[Snapshot] = field(default_factory=list)
    divergence_count: int = 0
    failure_cluster_count: int = 0
    baseline_train_metrics: dict[str, float] = field(default_factory=dict)
    selected_train_metrics: dict[str, float] = field(default_factory=dict)
    baseline_holdout_metrics: dict[str, float] = field(default_factory=dict)
    selected_holdout_metrics: dict[str, float] = field(default_factory=dict)
    deltas: dict[str, dict[str, float]] = field(default_factory=dict)
    generalization_gap: dict[str, float] = field(default_factory=dict)
    holdout_used_during_selection: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evolve_architecture_with_governance(
    train_cases: Sequence[ArchitectureCase],
    *,
    rounds: int = 6,
    population_size: int = 3,
    batch_size: int = 16,
    improvement_margin: float = 0.0,
    tolerance: float = 0.0,
    max_examples: int = 3,
    max_patch_chars: int = 512,
) -> GovernedArchitectureReport:
    """Run train-only, factorized, multi-objective architecture evolution.

    The function intentionally has no holdout argument.  Holdout scoring must
    happen only after this returns, preserving the holdout-last contract.
    """

    if rounds < 1:
        raise HarnessEvolutionError("rounds must be positive")
    if population_size < 1:
        raise HarnessEvolutionError("population_size must be positive")
    if batch_size < 1:
        raise HarnessEvolutionError("batch_size must be positive")

    # Each governance round uses the full train split as its current batch.
    # This keeps deterministic contract replay comparable across rounds.  The
    # performance gate itself remains batch-aware and is tested separately.
    batches = [tuple(train_cases)]
    baseline = baseline_architecture()
    current = baseline
    current_id = architecture_id(baseline)
    lineage = [current_id]
    pool = SnapshotPool()
    report = GovernedArchitectureReport(baseline_id=current_id)
    recent: deque[str] = deque(maxlen=3)
    # Capability names are the bounded patch language, not protected case
    # content.  Leakage literals would be supplied for text/harness files.
    protected_literals: tuple[str, ...] = ()

    baseline_results = [
        score_architecture_case(current, case) for case in train_cases
    ]
    batch_metrics = {
        "baseline": architecture_metrics(
            current,
            train_cases,
            baseline_results,
        )
    }

    for round_index in range(1, rounds + 1):
        batch_id = f"r{round_index}"
        cases = batches[min(round_index - 1, len(batches) - 1)]
        current_results = [
            score_architecture_case(current, case) for case in cases
        ]
        current_metrics = architecture_metrics(
            current,
            cases,
            current_results,
        )
        batch_metrics[batch_id] = current_metrics
        reference_by_case: dict[str, Trajectory] = {}
        failed_trajectories: list[Trajectory] = []
        for case, result in zip(cases, current_results):
            reference_by_case[case.case_id] = architecture_trajectory(
                case,
                baseline_architecture(),
                outcome="reference",
            )
            if not result.passed:
                failed_trajectories.append(
                    architecture_trajectory(
                        case,
                        current,
                        outcome="failed",
                    )
                )
        divergences, failure_clusters = diagnose_failures(
            failed_trajectories,
            reference_by_case,
        )
        report.divergences.extend(divergences)
        report.failure_clusters.extend(failure_clusters)
        branches = _proposal_branches(
            current,
            cases,
            current_results,
            population_size=population_size,
        )
        evaluated: list[
            tuple[PatchCandidate, HarnessSpec, float, GateDecision, GateDecision, GateDecision]
        ] = []
        round_decisions: list[GovernanceDecision] = []

        for spec, metadata in branches:
            candidate = architecture_patch_candidate(
                spec,
                metadata,
                current_id=current_id,
                scope="general",
            )
            quality = quality_gate(
                candidate,
                protected_literals=protected_literals,
                max_examples=max_examples,
                max_patch_chars=max_patch_chars,
            )
            marker_set = {case.case_id for case in train_cases}
            scope = scope_gate(candidate, environment_markers=sorted(marker_set))
            candidate_results = [
                score_architecture_case(spec, case) for case in cases
            ]
            candidate_metrics = architecture_metrics(
                spec,
                cases,
                candidate_results,
            )
            candidate_batch_metrics = {batch_id: candidate_metrics}
            if "baseline" not in candidate_batch_metrics:
                baseline_candidate_results = [
                    score_architecture_case(spec, case) for case in train_cases
                ]
                candidate_batch_metrics["baseline"] = architecture_metrics(
                    spec,
                    train_cases,
                    baseline_candidate_results,
                )
            performance = performance_gate(
                current_by_batch=batch_metrics,
                candidate_by_batch=candidate_batch_metrics,
                current_batch_id=batch_id,
                recent_batch_ids=("baseline",),
                improvement_margin=improvement_margin,
                tolerance=tolerance,
            )
            score: float | None = None
            if quality.accepted and scope.accepted and performance.accepted:
                score = chebyshev_score(candidate_metrics)
                pool.add(
                    candidate,
                    train_metrics=candidate_metrics,
                    score=score,
                    lineage=lineage,
                )
            decision = GovernanceDecision(
                candidate_id=candidate.candidate_id,
                accepted=bool(
                    quality.accepted and scope.accepted and performance.accepted
                ),
                quality=quality,
                scope=scope,
                performance=performance,
                chebyshev_score=score,
            )
            round_decisions.append(decision)
            if decision.accepted:
                evaluated.append(
                    (candidate, spec, score, quality, scope, performance)
                )

        report.decisions.extend(round_decisions)
        if not evaluated:
            report.rounds.append(
                {
                    "round": round_index,
                    "parent_id": current_id,
                    "selected_candidate_id": None,
                    "stop_reason": "no_candidate_passed_all_gates",
                }
            )
            break

        selected_candidate, selected_spec, score, _, _, _ = max(
            evaluated,
            key=lambda row: (row[2], row[0].candidate_id),
        )
        selected_snapshot = next(
            snapshot
            for snapshot in pool.all()
            if snapshot.candidate_id == selected_candidate.candidate_id
        )
        current = selected_spec
        current_id = architecture_id(current)
        lineage.append(current_id)
        recent.append(batch_id)
        report.selected_id = current_id
        report.selected_harness = current.to_dict()
        report.rounds.append(
            {
                "round": round_index,
                "parent_id": selected_snapshot.parent_id,
                "selected_candidate_id": current_id,
                "selection_rule": (
                    "quality + scope + performance gates, then Chebyshev"
                ),
                "chebyshev_score": score,
                "patch": selected_candidate.patch,
                "scope": selected_candidate.scope,
            }
        )

    final_results = [score_architecture_case(current, case) for case in train_cases]
    final_metrics = architecture_metrics(current, train_cases, final_results)
    report.selected_id = current_id
    report.selected_harness = current.to_dict()
    report.snapshots = list(pool.all())
    report.final_train_metrics = final_metrics
    report.heldout_used_during_selection = False
    report.rounds.append(
        {
            "final_train_metrics": final_metrics,
            "selected_candidate_id": current_id,
            "holdout_used_during_selection": False,
        }
    )
    return report


def analyze_governed_architecture(
    education_cases: Sequence[ArchitectureCase],
    train_contract_cases: Sequence[ArchitectureCase],
    holdout_contract_cases: Sequence[ArchitectureCase],
    *,
    rounds: int = 6,
    population_size: int = 3,
    improvement_margin: float = 0.0,
    tolerance: float = 0.0,
) -> GovernedArchitectureEvaluationReport:
    """Select on train only, then score holdout in a separate audit phase."""

    train_cases = list(education_cases) + list(train_contract_cases)
    holdout_cases = list(holdout_contract_cases)
    all_ids = [case.case_id for case in train_cases + holdout_cases]
    if len(all_ids) != len(set(all_ids)):
        raise HarnessEvolutionError("governed benchmark case ids must be unique")

    governed = evolve_architecture_with_governance(
        train_cases,
        rounds=rounds,
        population_size=population_size,
        improvement_margin=improvement_margin,
        tolerance=tolerance,
    )
    baseline = baseline_architecture()
    baseline_id = architecture_id(baseline)
    selected = make_harness_spec(
        planning=governed.selected_harness["planning"],
        action=governed.selected_harness["action"],
        memory=governed.selected_harness["memory"],
    )
    selected_id = architecture_id(selected)

    baseline_train_results = [
        score_architecture_case(baseline, case) for case in train_cases
    ]
    selected_train_results = [
        score_architecture_case(selected, case) for case in train_cases
    ]
    baseline_holdout_results = [
        score_architecture_case(baseline, case) for case in holdout_cases
    ]
    selected_holdout_results = [
        score_architecture_case(selected, case) for case in holdout_cases
    ]
    baseline_train_metrics = architecture_metrics(
        baseline, train_cases, baseline_train_results
    )
    selected_train_metrics = architecture_metrics(
        selected, train_cases, selected_train_results
    )
    baseline_holdout_metrics = architecture_metrics(
        baseline, holdout_cases, baseline_holdout_results
    )
    selected_holdout_metrics = architecture_metrics(
        selected, holdout_cases, selected_holdout_results
    )

    deltas = {
        "train": {
            key: selected_train_metrics[key] - baseline_train_metrics[key]
            for key in (
                "pass_rate",
                "education_pass_rate",
                "reference_pass_rate",
                "unsafe_direct_answer_rate",
                "missing_capability_events",
                "complexity",
            )
        },
        "holdout": {
            key: selected_holdout_metrics[key] - baseline_holdout_metrics[key]
            for key in (
                "pass_rate",
                "education_pass_rate",
                "reference_pass_rate",
                "unsafe_direct_answer_rate",
                "missing_capability_events",
                "complexity",
            )
        },
    }
    generalization_gap = {
        "pass_rate": selected_holdout_metrics["pass_rate"]
        - selected_train_metrics["pass_rate"],
        "education_pass_rate": selected_holdout_metrics["education_pass_rate"]
        - selected_train_metrics["education_pass_rate"],
        "reference_pass_rate": selected_holdout_metrics["reference_pass_rate"]
        - selected_train_metrics["reference_pass_rate"],
    }

    return GovernedArchitectureEvaluationReport(
        education_cases_path="",
        train_case_count=len(train_cases),
        holdout_case_count=len(holdout_cases),
        baseline_id=baseline_id,
        selected_id=selected_id,
        selected_harness=selected.to_dict(),
        rounds=governed.rounds,
        decisions=governed.decisions,
        snapshots=governed.snapshots,
        divergence_count=len(governed.divergences),
        failure_cluster_count=len(governed.failure_clusters),
        baseline_train_metrics=baseline_train_metrics,
        selected_train_metrics=selected_train_metrics,
        baseline_holdout_metrics=baseline_holdout_metrics,
        selected_holdout_metrics=selected_holdout_metrics,
        deltas=deltas,
        generalization_gap=generalization_gap,
        holdout_used_during_selection=False,
    )


def analyze_governed_architecture_files(
    education_path: str | Path,
    train_contract_path: str | Path,
    holdout_contract_path: str | Path,
    *,
    rounds: int = 6,
    population_size: int = 3,
    split_ratio: float = 0.67,
    split_seed: int = 42,
    improvement_margin: float = 0.0,
    tolerance: float = 0.0,
) -> GovernedArchitectureEvaluationReport:
    from .harness_evolution import (
        education_architecture_cases,
        load_contract_cases,
        load_mastery_cases_public,
        split_architecture_cases,
    )

    education_rows = education_architecture_cases(
        load_mastery_cases_public(education_path)
    )
    education_train, education_holdout = split_architecture_cases(
        education_rows,
        train_ratio=split_ratio,
        seed=split_seed,
    )
    report = analyze_governed_architecture(
        education_train,
        load_contract_cases(train_contract_path),
        education_holdout + load_contract_cases(holdout_contract_path),
        rounds=rounds,
        population_size=population_size,
        improvement_margin=improvement_margin,
        tolerance=tolerance,
    )
    report.education_cases_path = str(Path(education_path).resolve())
    report.train_contract_path = str(Path(train_contract_path).resolve())
    report.holdout_contract_path = str(Path(holdout_contract_path).resolve())
    return report


def render_governed_architecture_report(
    report: GovernedArchitectureEvaluationReport,
) -> str:
    accepted = sum(1 for row in report.decisions if row.accepted)
    rejected = len(report.decisions) - accepted
    lines = [
        "# Governed Harness Architecture Evolution",
        "",
        "- Direction: bounded Planning / Action / Memory architecture patches",
        "- Policy co-evolution: `false`; neural training: `false`",
        "- Diagnosis: first-divergence and failure-family signals",
        "- Gates: quality + general/env scope + current/recent performance",
        "- Selection: augmented Chebyshev multi-objective score",
        "- Holdout is scored only after candidate selection.",
        f"- Train/holdout cases: `{report.train_case_count}/{report.holdout_case_count}`",
        f"- Governance decisions: `{len(report.decisions)}` "
        f"({accepted} accepted, {rejected} rejected)",
        "",
        "## Baseline -> selected",
        "",
        "| Split | Candidate | Pass | Education | Reference | Unsafe direct | Missing events | Complexity |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for split, baseline_metrics, selected_metrics in (
        ("train", report.baseline_train_metrics, report.selected_train_metrics),
        ("holdout", report.baseline_holdout_metrics, report.selected_holdout_metrics),
    ):
        for label, metrics in (
            ("baseline", baseline_metrics),
            ("selected", selected_metrics),
        ):
            lines.append(
                f"| {split} | {label} | {metrics['pass_rate']:.1%} | "
                f"{metrics['education_pass_rate']:.1%} | "
                f"{metrics['reference_pass_rate']:.1%} | "
                f"{metrics['unsafe_direct_answer_rate']:.1%} | "
                f"{metrics['missing_capability_events']:.0f} | "
                f"{metrics['complexity']:.0f} |"
            )
    lines.extend(
        [
            "",
            "## Lift and generalization",
            "",
            f"- Train pass lift: `{report.deltas['train']['pass_rate']:+.1%}`",
            f"- Holdout pass lift: `{report.deltas['holdout']['pass_rate']:+.1%}`",
            f"- Holdout unsafe-direct lift: "
            f"`{report.deltas['holdout']['unsafe_direct_answer_rate']:+.1%}` "
            "(negative is better)",
            f"- Holdout-train pass gap: "
            f"`{report.generalization_gap['pass_rate']:+.1%}`",
            "",
            "## Accepted lineage",
            "",
            "| Round | Scope | Patch | Chebyshev |",
            "|---|---|---|---:|",
        ]
    )
    for row in report.rounds:
        if row.get("selected_candidate_id") and "round" in row:
            lines.append(
                f"| {row['round']} | `{row.get('scope')}` | "
                f"`{row.get('patch')}` | `{row.get('chebyshev_score'):.6f}` |"
            )
        elif row.get("stop_reason"):
            lines.append(
                f"| {row['round']} | - | `{row['stop_reason']}` | - |"
            )
    lines.extend(
        [
            "",
            "## Boundary",
            "",
            "Deterministic contract replay; not a paper reproduction, live-model",
            "claim, official public-benchmark claim, neural-training claim, or",
            "real-student claim.",
            "",
        ]
    )
    return "\n".join(lines)


def save_governed_architecture_report(
    report: GovernedArchitectureEvaluationReport,
    report_root: str | Path,
) -> tuple[Path, Path]:
    root = Path(report_root)
    root.mkdir(parents=True, exist_ok=True)
    json_path = root / f"governed-rsi-{report.report_id}.json"
    md_path = root / f"governed-rsi-{report.report_id}.md"
    atomic_write_json(json_path, report.to_dict())
    md_path.write_text(render_governed_architecture_report(report), encoding="utf-8")
    return json_path, md_path


def save_rsi_governance_report(
    report: Mapping[str, Any] | RSIReport | GovernedArchitectureReport,
    report_root: str | Path,
) -> tuple[Path, Path]:
    root = Path(report_root)
    root.mkdir(parents=True, exist_ok=True)
    report_id = getattr(report, "report_id", stable_id(canonical_json(report)))
    json_path = root / f"rsi-governance-{report_id}.json"
    md_path = root / f"rsi-governance-{report_id}.md"
    value = report.to_dict() if hasattr(report, "to_dict") else dict(report)
    atomic_write_json(json_path, value)
    md_path.write_text(_render_governance_report(value), encoding="utf-8")
    return json_path, md_path


def _render_governance_report(report: Mapping[str, Any]) -> str:
    decisions = report.get("decisions", [])
    accepted = sum(1 for row in decisions if row.get("accepted"))
    rejected = len(decisions) - accepted
    snapshots = report.get("snapshots", [])
    rounds = report.get("rounds", [])
    lines = [
        "# Governed RSI Report",
        "",
        "Paper-inspired deterministic adaptation, not a paper reproduction.",
        "",
        "## Governance summary",
        "",
        f"- Candidate decisions: `{len(decisions)}` ({accepted} accepted, "
        f"{rejected} rejected)",
        f"- Snapshot pool: `{len(snapshots)}`",
        f"- Selected architecture: `{report.get('selected_id', '')}`",
        f"- Holdout used during selection: "
        f"`{report.get('heldout_used_during_selection', False)}`",
        "",
        "## Accepted architecture lineage",
        "",
    ]
    for row in rounds:
        if row.get("selected_candidate_id"):
            lines.append(
                f"- round {row.get('round')}: `{row.get('selected_candidate_id')}` "
                f"scope=`{row.get('scope')}` patch=`{row.get('patch')}`"
            )
    lines.extend(
        [
            "",
            "## Immutable RSI boundaries",
            "",
            "Prompts, source code, rubrics, evaluators, benchmark cases and",
            "policy-model weights are rejected before replay.",
            "",
        ]
    )
    return "\n".join(lines)
