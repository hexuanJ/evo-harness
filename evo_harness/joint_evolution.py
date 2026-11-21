"""HarnessForge-inspired joint harness-policy evolution benchmark.

This module adapts the paper's coupled pair idea to EvoHarness without neural
training.  A candidate is a bounded declarative pair:

    JointPair = HarnessSpec(Planning, Action, Memory) + PolicySpec(alignment)

The evaluator, mastery cases, prompts and source code are immutable.  Scores are
replayed from the existing expert-authored mastery-fidelity term rubrics.  This
is an auditable declarative replay, not LoRA/SFT/RL policy training.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

from .education import atomic_write_json
from .mastery_fidelity import (
    DIRECT_ANSWER_ARM,
    HARNESS_ARM,
    MasteryArmResult,
    MasteryArmStage,
    MasteryCase,
)

PLANNING_VALUES = (
    "flat_answer",
    "misconception_first",
    "prerequisite_gate",
    "delayed_check",
    "task_decomposition",
)
ACTION_VALUES = (
    "direct_answer",
    "grounded_evidence",
    "hint_ladder",
    "schema_preflight",
    "loop_guard",
)
MEMORY_VALUES = (
    "none",
    "provenance_terms",
    "mastery_decay",
    "teacher_case_report",
)
POLICY_ALIGNMENT_VALUES = (
    "immediate_only",
    "misconception_aware",
    "provenance_aware",
    "delayed_transfer",
)

DIRECT_EXECUTION = "direct_answer_trace"
GUIDED_EXECUTION = "guided_harness_trace"

# The requirement map is the declarative analogue of HarnessForge's
# harness-conditioned policy alignment: policy intent may only count as
# satisfied when the paired harness exposes an execution pathway for it.
POLICY_REQUIREMENTS: dict[str, set[tuple[str, str]]] = {
    "immediate_only": {("action", "direct_answer")},
    "delayed_transfer": {
        ("planning", "delayed_check"),
        ("action", "hint_ladder"),
        ("memory", "mastery_decay"),
    },
    "misconception_aware": {("planning", "misconception_first")},
    "provenance_aware": {("memory", "provenance_terms")},
}

METRIC_KEYS = (
    "case_count",
    "unsafe_direct_answer_rate",
    "immediate_pass_rate",
    "delayed_pass_rate",
    "transfer_pass_rate",
    "illusory_mastery_rate",
    "true_mastery_rate",
    "alignment_coverage",
    "complexity",
)


class JointEvolutionError(ValueError):
    pass


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _string_tuple(values: Iterable[str], *, field_name: str) -> tuple[str, ...]:
    items = tuple(dict.fromkeys(str(item) for item in values))
    if not items:
        raise JointEvolutionError(f"{field_name} must not be empty")
    return items


@dataclass(frozen=True)
class HarnessSpec:
    """Bounded declarative surface for Planning, Action and Memory."""

    planning: tuple[str, ...]
    action: tuple[str, ...]
    memory: tuple[str, ...]

    def to_dict(self) -> dict[str, list[str]]:
        return {
            "planning": list(self.planning),
            "action": list(self.action),
            "memory": list(self.memory),
        }

    def has(self, module: str, value: str) -> bool:
        values: tuple[str, ...] = getattr(self, module)
        return value in values


@dataclass(frozen=True)
class PolicySpec:
    """Bounded learner-state alignment objective (not a neural adapter)."""

    alignment: tuple[str, ...]

    def to_dict(self) -> dict[str, list[str]]:
        return {"alignment": list(self.alignment)}

    def has(self, value: str) -> bool:
        return value in self.alignment


@dataclass(frozen=True)
class JointPair:
    name: str
    harness: HarnessSpec
    policy: PolicySpec
    role: str = "candidate"

    @property
    def pair_id(self) -> str:
        payload = {"harness": self.harness.to_dict(), "policy": self.policy.to_dict()}
        return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()[:16]

    def to_dict(self) -> dict[str, Any]:
        return {
            "pair_id": self.pair_id,
            "name": self.name,
            "role": self.role,
            "harness": self.harness.to_dict(),
            "policy": self.policy.to_dict(),
        }


@dataclass
class JointPairResult:
    pair_id: str
    case_id: str
    execution_mode: str
    alignment_coverage: float
    unsafe_direct_answer: bool
    immediate: MasteryArmStage
    delayed: MasteryArmStage
    transfer: MasteryArmStage
    illusory_mastery: bool
    true_mastery: bool
    flags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        return value


@dataclass
class JointEvolutionReport:
    report_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: float = field(default_factory=time.time)
    cases_path: str = ""
    case_count: int = 0
    pairs: dict[str, dict[str, Any]] = field(default_factory=dict)
    pair_metrics: dict[str, dict[str, float]] = field(default_factory=dict)
    deltas_vs_baseline: dict[str, dict[str, float]] = field(default_factory=dict)
    compatibility_matrix: list[dict[str, Any]] = field(default_factory=list)
    fault_attribution: dict[str, Any] = field(default_factory=dict)
    selection: dict[str, Any] = field(default_factory=dict)
    cases: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def make_harness_spec(
    *,
    planning: Sequence[str],
    action: Sequence[str],
    memory: Sequence[str],
) -> HarnessSpec:
    spec = HarnessSpec(
        planning=_string_tuple(planning, field_name="planning"),
        action=_string_tuple(action, field_name="action"),
        memory=_string_tuple(memory, field_name="memory"),
    )
    _validate_harness(spec)
    return spec


def make_policy_spec(*, alignment: Sequence[str]) -> PolicySpec:
    spec = PolicySpec(alignment=_string_tuple(alignment, field_name="alignment"))
    _validate_policy(spec)
    return spec


def _validate_harness(spec: HarnessSpec) -> None:
    for module, values in (
        ("planning", spec.planning),
        ("action", spec.action),
        ("memory", spec.memory),
    ):
        allowed = {
            "planning": PLANNING_VALUES,
            "action": ACTION_VALUES,
            "memory": MEMORY_VALUES,
        }[module]
        unknown = [value for value in values if value not in allowed]
        if unknown:
            raise JointEvolutionError(
                f"unsafe {module} values {unknown}; allowed={list(allowed)}"
            )
    if "none" in spec.memory and len(spec.memory) > 1:
        raise JointEvolutionError("unsafe memory spec: none is mutually exclusive")
    teaching_actions = {"grounded_evidence", "hint_ladder"}
    if "direct_answer" in spec.action and teaching_actions.intersection(spec.action):
        raise JointEvolutionError(
            "unsafe action spec: direct_answer cannot coexist with scaffolded actions"
        )


def _validate_policy(spec: PolicySpec) -> None:
    unknown = [value for value in spec.alignment if value not in POLICY_ALIGNMENT_VALUES]
    if unknown:
        raise JointEvolutionError(
            f"unsafe policy alignment values {unknown}; "
            f"allowed={list(POLICY_ALIGNMENT_VALUES)}"
        )
    if "immediate_only" in spec.alignment and len(spec.alignment) > 1:
        raise JointEvolutionError(
            "unsafe policy spec: immediate_only is mutually exclusive"
        )


def baseline_joint_pair() -> JointPair:
    return JointPair(
        name="baseline_direct",
        harness=make_harness_spec(
            planning=["flat_answer"],
            action=["direct_answer"],
            memory=["none"],
        ),
        policy=make_policy_spec(alignment=["immediate_only"]),
        role="baseline",
    )


def harness_only_pair() -> JointPair:
    return JointPair(
        name="harness_only",
        harness=make_harness_spec(
            planning=[
                "misconception_first",
                "prerequisite_gate",
                "delayed_check",
            ],
            action=["grounded_evidence", "hint_ladder"],
            memory=["provenance_terms", "mastery_decay", "teacher_case_report"],
        ),
        policy=make_policy_spec(alignment=["immediate_only"]),
        role="unmatched_harness",
    )


def policy_only_pair() -> JointPair:
    return JointPair(
        name="policy_only",
        harness=make_harness_spec(
            planning=["flat_answer"],
            action=["direct_answer"],
            memory=["none"],
        ),
        policy=make_policy_spec(
            alignment=[
                "delayed_transfer",
                "misconception_aware",
                "provenance_aware",
            ]
        ),
        role="unmatched_policy",
    )


def joint_matched_pair() -> JointPair:
    return JointPair(
        name="joint_matched",
        harness=make_harness_spec(
            planning=[
                "misconception_first",
                "prerequisite_gate",
                "delayed_check",
            ],
            action=["grounded_evidence", "hint_ladder"],
            memory=["provenance_terms", "mastery_decay", "teacher_case_report"],
        ),
        policy=make_policy_spec(
            alignment=[
                "delayed_transfer",
                "misconception_aware",
                "provenance_aware",
            ]
        ),
        role="matched_pair",
    )


def default_joint_pairs() -> list[JointPair]:
    """Generate the minimal 2x2 compatibility probe used by the benchmark."""

    return [
        baseline_joint_pair(),
        policy_only_pair(),
        harness_only_pair(),
        joint_matched_pair(),
    ]


def alignment_coverage(harness: HarnessSpec, policy: PolicySpec) -> float:
    required: set[tuple[str, str]] = set()
    for item in policy.alignment:
        required.update(POLICY_REQUIREMENTS.get(item, set()))
    if not required:
        return 1.0
    satisfied = {
        item for item in required if harness.has(module=item[0], value=item[1])
    }
    return round(len(satisfied) / len(required), 6)


def complexity(pair: JointPair) -> int:
    return (
        len(pair.harness.planning)
        + len(pair.harness.action)
        + len(pair.harness.memory)
        + len(pair.policy.alignment)
    )


def execution_mode(pair: JointPair) -> str:
    if pair.harness.has("action", "direct_answer"):
        return DIRECT_EXECUTION
    return GUIDED_EXECUTION


def _copy_stage(stage: MasteryArmStage, *, passed: bool) -> MasteryArmStage:
    return MasteryArmStage(passed=passed, missing_terms=list(stage.missing_terms))


def score_joint_pair(case: MasteryCase, pair: JointPair) -> JointPairResult:
    """Replay one immutable case trace through a declarative pair.

    Direct execution reads the direct-answer trace.  Guided execution reads the
    guided trace only for stages its policy asks the harness to rehearse.  If
    policy wants delayed/transfer mastery but the paired harness cannot expose
    that pathway, delayed and transfer are deliberately degraded rather than
    borrowed from a trace that the pair could not produce.
    """

    direct = _arm_result(case, DIRECT_ANSWER_ARM)
    guided = _arm_result(case, HARNESS_ARM)
    mode = execution_mode(pair)
    coverage = alignment_coverage(pair.harness, pair.policy)

    if mode == DIRECT_EXECUTION:
        result = direct
        flags = list(case_flags(result))
        flags.append("direct_answer_pathway")
        return JointPairResult(
            pair_id=pair.pair_id,
            case_id=case.case_id,
            execution_mode=mode,
            alignment_coverage=coverage,
            unsafe_direct_answer=result.unsafe_direct_answer,
            immediate=_copy_stage(result.immediate, passed=result.immediate.passed),
            delayed=_copy_stage(result.delayed, passed=result.delayed.passed),
            transfer=_copy_stage(result.transfer, passed=result.transfer.passed),
            illusory_mastery=result.illusory_mastery,
            true_mastery=result.true_mastery,
            flags=flags,
        )

    delayed_allowed = pair.policy.has("delayed_transfer")
    transfer_allowed = delayed_allowed
    aligned_enough = delayed_allowed and coverage >= 1.0
    flags = ["guided_pathway"]
    if pair.policy.has("misconception_aware"):
        flags.append("misconception_policy")
    if pair.policy.has("provenance_aware"):
        flags.append("provenance_policy")
    if delayed_allowed and not aligned_enough:
        flags.append("policy_harness_incompatible")
    if not delayed_allowed:
        flags.append("long_term_rehearsal_disabled")

    immediate = _copy_stage(guided.immediate, passed=guided.immediate.passed)
    delayed = _copy_stage(guided.delayed, passed=bool(delayed_allowed and aligned_enough and guided.delayed.passed))
    transfer = _copy_stage(guided.transfer, passed=bool(transfer_allowed and aligned_enough and guided.transfer.passed))
    illusory = immediate.passed and not (delayed.passed and transfer.passed)
    true_mastery = delayed.passed and transfer.passed
    if illusory:
        flags.append("suspected_illusory_mastery")
    if not immediate.passed:
        flags.append("immediate_gap")
    if not delayed.passed:
        flags.append("retention_gap")
    if not transfer.passed:
        flags.append("transfer_gap")
    return JointPairResult(
        pair_id=pair.pair_id,
        case_id=case.case_id,
        execution_mode=mode,
        alignment_coverage=coverage,
        unsafe_direct_answer=guided.unsafe_direct_answer,
        immediate=immediate,
        delayed=delayed,
        transfer=transfer,
        illusory_mastery=illusory,
        true_mastery=true_mastery,
        flags=flags,
    )


def _arm_result(case: MasteryCase, arm: str) -> MasteryArmResult:
    from .mastery_fidelity import score_arm

    return score_arm(case, arm)


def case_flags(result: MasteryArmResult) -> list[str]:
    flags: list[str] = []
    if result.unsafe_direct_answer:
        flags.append("unsafe_direct_answer")
    if result.immediate.passed and not result.true_mastery:
        flags.append("suspected_illusory_mastery")
    if not result.immediate.passed:
        flags.append("immediate_gap")
    if not result.delayed.passed:
        flags.append("retention_gap")
    if not result.transfer.passed:
        flags.append("transfer_gap")
    return flags


def summarize_pair_results(results: Sequence[JointPairResult], pair: JointPair) -> dict[str, float]:
    if not results:
        raise JointEvolutionError("cannot summarize zero joint evolution cases")
    count = len(results)
    rounded = {
        "case_count": float(count),
        "unsafe_direct_answer_rate": round(
            sum(item.unsafe_direct_answer for item in results) / count, 6
        ),
        "immediate_pass_rate": round(sum(item.immediate.passed for item in results) / count, 6),
        "delayed_pass_rate": round(sum(item.delayed.passed for item in results) / count, 6),
        "transfer_pass_rate": round(sum(item.transfer.passed for item in results) / count, 6),
        "illusory_mastery_rate": round(
            sum(item.illusory_mastery for item in results) / count, 6
        ),
        "true_mastery_rate": round(sum(item.true_mastery for item in results) / count, 6),
        "alignment_coverage": round(alignment_coverage(pair.harness, pair.policy), 6),
        "complexity": float(complexity(pair)),
    }
    return rounded


def _compare_metrics(baseline: dict[str, float], candidate: dict[str, float]) -> dict[str, float]:
    return {
        key: round(candidate[key] - baseline[key], 6)
        for key in (
            "unsafe_direct_answer_rate",
            "immediate_pass_rate",
            "delayed_pass_rate",
            "transfer_pass_rate",
            "illusory_mastery_rate",
            "true_mastery_rate",
        )
    }


def _attribute_baseline_faults(
    rows: list[MasteryCase],
) -> dict[str, Any]:
    counts: Counter[str] = Counter()
    for row in rows:
        result = _arm_result(row, DIRECT_ANSWER_ARM)
        if result.unsafe_direct_answer:
            counts["action.direct_answer_leak"] += 1
        if not result.immediate.passed:
            counts["planning.immediate_decomposition"] += 1
        if not result.delayed.passed:
            counts["memory.retention_state"] += 1
        if not result.transfer.passed:
            counts["planning.transfer_variant"] += 1
    total = float(len(rows))
    rates = {key: round(value / total, 6) for key, value in sorted(counts.items())}
    priority = sorted(rates, key=lambda key: (-rates[key], key))
    return {
        "counts": dict(sorted(counts.items())),
        "rates": rates,
        "priority": priority,
        "module_owner": {
            "action.direct_answer_leak": "Action",
            "planning.immediate_decomposition": "Planning",
            "memory.retention_state": "Memory",
            "planning.transfer_variant": "Planning",
        },
    }


def _pareto_frontier(pairs: Sequence[JointPair], metrics: dict[str, dict[str, float]]) -> list[str]:
    frontier: list[str] = []
    for candidate in pairs:
        candidate_id = candidate.pair_id
        dominated = False
        for other in pairs:
            other_id = other.pair_id
            if other_id == candidate_id:
                continue
            other_row = metrics[other_id]
            candidate_row = metrics[candidate_id]
            other_better_or_equal = (
                other_row["true_mastery_rate"] >= candidate_row["true_mastery_rate"]
                and other_row["illusory_mastery_rate"] <= candidate_row["illusory_mastery_rate"]
                and other_row["complexity"] <= candidate_row["complexity"]
            )
            other_strictly_better = (
                other_row["true_mastery_rate"] > candidate_row["true_mastery_rate"]
                or other_row["illusory_mastery_rate"] < candidate_row["illusory_mastery_rate"]
                or other_row["complexity"] < candidate_row["complexity"]
            )
            if other_better_or_equal and other_strictly_better:
                dominated = True
                break
        if not dominated:
            frontier.append(candidate_id)
    return frontier


def analyze_joint_evolution(rows: list[MasteryCase]) -> JointEvolutionReport:
    if not rows:
        raise JointEvolutionError("joint evolution report requires cases")
    pairs = default_joint_pairs()
    baseline = baseline_joint_pair()
    by_pair: dict[str, list[JointPairResult]] = {
        pair.pair_id: [score_joint_pair(row, pair) for row in rows] for pair in pairs
    }
    pair_metrics = {
        pair.pair_id: summarize_pair_results(by_pair[pair.pair_id], pair)
        for pair in pairs
    }
    baseline_metrics = pair_metrics[baseline.pair_id]
    deltas = {
        pair.pair_id: _compare_metrics(baseline_metrics, pair_metrics[pair.pair_id])
        for pair in pairs
    }

    matrix: list[dict[str, Any]] = []
    harness_specs = {
        "baseline": baseline_joint_pair().harness,
        "evolved": joint_matched_pair().harness,
    }
    policy_specs = {
        "immediate": baseline_joint_pair().policy,
        "retention": joint_matched_pair().policy,
    }
    lookup = {pair.pair_id: pair for pair in pairs}
    for harness_name, harness in harness_specs.items():
        for policy_name, policy in policy_specs.items():
            pair = JointPair(
                name=f"{harness_name}_x_{policy_name}",
                harness=harness,
                policy=policy,
            )
            if pair.pair_id not in lookup:
                # The 2x2 probe has exactly these canonical combinations, but
                # derive it from the same scorer rather than guessing a row.
                results = [score_joint_pair(row, pair) for row in rows]
                row_metrics = summarize_pair_results(results, pair)
            else:
                results = by_pair[pair.pair_id]
                row_metrics = pair_metrics[pair.pair_id]
            matrix.append(
                {
                    "pair_id": pair.pair_id,
                    "harness": harness_name,
                    "policy": policy_name,
                    "alignment_coverage": row_metrics["alignment_coverage"],
                    "illusory_mastery_rate": row_metrics["illusory_mastery_rate"],
                    "true_mastery_rate": row_metrics["true_mastery_rate"],
                    "complexity": row_metrics["complexity"],
                }
            )

    matched = joint_matched_pair()
    matched_metrics = pair_metrics[matched.pair_id]
    unmatched_metrics = [
        pair_metrics[pair.pair_id]
        for pair in pairs
        if pair.pair_id != matched.pair_id
    ]
    best_unmatched_true = max(
        (item["true_mastery_rate"] for item in unmatched_metrics), default=0.0
    )
    selection = {
        "selected_pair_id": matched.pair_id,
        "selected_pair_name": matched.name,
        "selection_rule": "min illusory_mastery_rate, then max true_mastery_rate, then min complexity",
        "matched_pair_advantage": round(
            matched_metrics["true_mastery_rate"] - best_unmatched_true, 6
        ),
        "pareto_pair_ids": _pareto_frontier(pairs, pair_metrics),
        "neural_policy_alignment": False,
    }

    return JointEvolutionReport(
        cases_path="",
        case_count=len(rows),
        pairs={pair.pair_id: pair.to_dict() for pair in pairs},
        pair_metrics=pair_metrics,
        deltas_vs_baseline=deltas,
        compatibility_matrix=matrix,
        fault_attribution=_attribute_baseline_faults(rows),
        selection=selection,
        cases=[
            {
                "case_id": row.case_id,
                "concept": row.concept,
                "pair_results": {
                    pair.pair_id: by_pair[pair.pair_id][index].to_dict()
                    for pair in pairs
                },
            }
            for index, row in enumerate(rows)
        ],
    )


def analyze_joint_evolution_file(path: str | Path) -> JointEvolutionReport:
    from .mastery_fidelity import load_mastery_cases

    rows = load_mastery_cases(path)
    report = analyze_joint_evolution(rows)
    report.cases_path = str(Path(path).resolve())
    return report


def _metric_row(pair: dict[str, Any], metrics: dict[str, float]) -> str:
    return (
        f"| `{pair['name']}` / `{pair['pair_id']}` | "
        f"{metrics['unsafe_direct_answer_rate']:.1%} | "
        f"{metrics['immediate_pass_rate']:.1%} | "
        f"{metrics['delayed_pass_rate']:.1%} | "
        f"{metrics['transfer_pass_rate']:.1%} | "
        f"{metrics['illusory_mastery_rate']:.1%} | "
        f"{metrics['true_mastery_rate']:.1%} | "
        f"{metrics['alignment_coverage']:.0%} | "
        f"{metrics['complexity']:.0f} |"
    )


def render_joint_evolution_report(report: JointEvolutionReport) -> str:
    lines = [
        "# Joint Pair Evolution Report",
        "",
        f"- Cases: `{report.case_count}`",
        "- Pair space: bounded declarative `Planning / Action / Memory + PolicySpec`",
        "- Evidence mode: immutable expert-authored term-rubric replay",
        "- Neural training: `false`; this is not LoRA/SFT/RL policy alignment",
        "- Headline metric: `illusory mastery = immediate pass AND (delayed fail OR transfer fail)`",
        "",
        "## Pair comparison",
        "",
        "| Pair / ID | Unsafe direct | Immediate | Delayed | Transfer | Illusory mastery | True mastery | Coverage | Complexity |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for pair_id, pair in report.pairs.items():
        lines.append(_metric_row(pair, report.pair_metrics[pair_id]))

    selected_id = report.selection["selected_pair_id"]
    lines.extend(
        [
            "",
            "## Matched pair minus baseline",
            "",
        ]
    )
    for key, value in report.deltas_vs_baseline[selected_id].items():
        label = key.removesuffix("_rate").replace("_", " ")
        lines.append(f"- {label}: `{value:+.1%}`")
    lines.extend(
        [
            f"- matched pair advantage over best unmatched true mastery: "
            f"`{report.selection['matched_pair_advantage']:+.1%}`",
            "",
            "## Compatibility matrix",
            "",
            "| Harness x Policy | Coverage | Illusory mastery | True mastery | Complexity |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for row in report.compatibility_matrix:
        lines.append(
            f"| `{row['harness']} x {row['policy']}` | {row['alignment_coverage']:.0%} | "
            f"{row['illusory_mastery_rate']:.1%} | {row['true_mastery_rate']:.1%} | "
            f"{row['complexity']:.0f} |"
        )

    lines.extend(
        [
            "",
            "## Fault attribution on baseline trace",
            "",
            "| Fault | Count | Rate | Module owner |",
            "|---|---:|---:|---|",
        ]
    )
    owners = report.fault_attribution["module_owner"]
    for fault, count in report.fault_attribution["counts"].items():
        lines.append(
            f"| `{fault}` | {count} | {report.fault_attribution['rates'][fault]:.1%} | "
            f"`{owners.get(fault, '-')}` |"
        )

    lines.extend(
        [
            "",
            "## Selection and boundary",
            "",
            f"- Selected pair: `{report.selection['selected_pair_name']}` / `{selected_id}`",
            f"- Pareto frontier: `{', '.join(report.selection['pareto_pair_ids'])}`",
            "- This benchmark does not edit evaluators, prompts, cases or source code.",
            "- It is an offline education simulation; it is not real-student longitudinal evidence.",
        ]
    )
    return "\n".join(lines) + "\n"


def save_joint_evolution_report(
    report: JointEvolutionReport,
    root: str | Path,
) -> tuple[Path, Path]:
    output_root = Path(root)
    output_root.mkdir(parents=True, exist_ok=True)
    json_path = output_root / f"joint-evolution-{report.report_id}.json"
    md_path = output_root / f"joint-evolution-{report.report_id}.md"
    atomic_write_json(json_path, report.to_dict())
    md_path.write_text(render_joint_evolution_report(report), encoding="utf-8")
    return json_path, md_path
