"""Harness-only architecture evolution benchmark.

This module deliberately removes the policy side of v0.33's joint-pair probe.
It inherits HarnessForge's useful idea that a harness is a bounded
``Planning / Action / Memory`` surface, but does **not** claim co-evolution,
LoRA/SFT/RL, or a reproduction of the paper.  The RSI candidate is an
architecture patch only.

The benchmark has two case families:

1. The existing 30-case education mastery-fidelity suite (primary).
2. Eighteen immutable, reference-inspired offline contract probes named
   ``toolhop_like``, ``api_bank_like`` and ``searchqa_like``.  They test generic
   planning/action/memory contracts.  They are **not** the official ToolHop,
   API-Bank or SearchQA datasets.

All scores are deterministic capability-contract replay.  They measure whether
a proposed architecture exposes the pathway a case requires; they do not model
a real learner or replace a live model benchmark.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

from .education import atomic_write_json
from .joint_evolution import HarnessSpec, make_harness_spec
from .mastery_fidelity import DIRECT_ANSWER_ARM, MasteryCase, score_arm

SUITE_VALUES = (
    "education_mastery",
    "toolhop_like",
    "api_bank_like",
    "searchqa_like",
)
REFERENCE_SUITES = SUITE_VALUES[1:]

PLANNING_SURFACE = (
    "flat_answer",
    "misconception_first",
    "prerequisite_gate",
    "delayed_check",
    "task_decomposition",
)
ACTION_SURFACE = (
    "direct_answer",
    "grounded_evidence",
    "hint_ladder",
    "schema_preflight",
    "loop_guard",
)
MEMORY_SURFACE = (
    "none",
    "provenance_terms",
    "mastery_decay",
    "teacher_case_report",
)

TEACHING_ACTIONS = {"grounded_evidence", "hint_ladder"}


class HarnessEvolutionError(ValueError):
    pass


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True)
class ArchitectureCase:
    """An immutable capability requirement, independent of any policy objective."""

    case_id: str
    suite: str
    description: str
    required_planning: tuple[str, ...]
    required_action: tuple[str, ...]
    required_memory: tuple[str, ...]
    fault_labels: tuple[str, ...]
    complexity: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def requirements(self) -> dict[str, tuple[str, ...]]:
        return {
            "planning": self.required_planning,
            "action": self.required_action,
            "memory": self.required_memory,
        }


@dataclass
class ArchitectureCaseResult:
    case_id: str
    suite: str
    passed: bool
    unsafe_direct_answer: bool
    missing_capabilities: dict[str, list[str]]
    fault_labels: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class HarnessArchitectureReport:
    report_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: float = field(default_factory=time.time)
    education_cases_path: str = ""
    contract_cases_path: str = ""
    case_count: int = 0
    candidates: dict[str, dict[str, Any]] = field(default_factory=dict)
    metrics: dict[str, dict[str, float]] = field(default_factory=dict)
    deltas_vs_baseline: dict[str, dict[str, float]] = field(default_factory=dict)
    fault_attribution: dict[str, Any] = field(default_factory=dict)
    proposed_next_patch: dict[str, Any] | None = None
    selection: dict[str, Any] = field(default_factory=dict)
    cases: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class HarnessEvolutionExperimentReport:
    """Train/holdout record for fault-guided architecture-only evolution."""

    report_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: float = field(default_factory=time.time)
    education_cases_path: str = ""
    train_contract_path: str = ""
    holdout_contract_path: str = ""
    split_seed: int = 42
    train_ratio: float = 0.67
    rounds_requested: int = 0
    rounds_executed: int = 0
    population_size: int = 0
    train_case_count: int = 0
    holdout_case_count: int = 0
    baseline_id: str = ""
    final_candidate_id: str = ""
    rounds: list[dict[str, Any]] = field(default_factory=list)
    archive: dict[str, dict[str, Any]] = field(default_factory=dict)
    baseline_train_metrics: dict[str, float] = field(default_factory=dict)
    final_train_metrics: dict[str, float] = field(default_factory=dict)
    baseline_holdout_metrics: dict[str, float] = field(default_factory=dict)
    final_holdout_metrics: dict[str, float] = field(default_factory=dict)
    final_vs_baseline_train: dict[str, float] = field(default_factory=dict)
    final_vs_baseline_holdout: dict[str, float] = field(default_factory=dict)
    generalization_gap: dict[str, float] = field(default_factory=dict)
    residual_holdout_faults: dict[str, Any] = field(default_factory=dict)
    minimal_candidate_id: str = ""
    minimal_harness: dict[str, Any] = field(default_factory=dict)
    removed_capabilities: list[dict[str, str]] = field(default_factory=list)
    minimal_train_metrics: dict[str, float] = field(default_factory=dict)
    minimal_holdout_metrics: dict[str, float] = field(default_factory=dict)
    minimal_complexity_reduction: float = 0.0
    minimal_prune_checks: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def make_architecture_case(
    raw: dict[str, Any], *, source: str = "<memory>"
) -> ArchitectureCase:
    for key in (
        "case_id",
        "suite",
        "description",
        "required_planning",
        "required_action",
        "required_memory",
        "fault_labels",
        "complexity",
    ):
        if key not in raw:
            raise HarnessEvolutionError(f"{source}: missing field {key}")
    suite = str(raw["suite"])
    if suite not in SUITE_VALUES:
        raise HarnessEvolutionError(f"{source}: unsupported suite {suite}")
    try:
        complexity = int(raw["complexity"])
    except (TypeError, ValueError) as exc:
        raise HarnessEvolutionError(f"{source}: complexity must be an integer") from exc
    if complexity < 1:
        raise HarnessEvolutionError(f"{source}: complexity must be positive")
    row = ArchitectureCase(
        case_id=str(raw["case_id"]),
        suite=suite,
        description=str(raw["description"]),
        required_planning=_string_tuple(
            raw["required_planning"], field_name="required_planning"
        ),
        required_action=_string_tuple(
            raw["required_action"], field_name="required_action"
        ),
        required_memory=_string_tuple(
            raw["required_memory"], field_name="required_memory"
        ),
        fault_labels=_string_tuple(raw["fault_labels"], field_name="fault_labels"),
        complexity=complexity,
    )
    _validate_requirements(row)
    return row


def _string_tuple(values: Iterable[str], *, field_name: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(str(value) for value in values))


def _validate_requirements(case: ArchitectureCase) -> None:
    allowed = {
        "planning": PLANNING_SURFACE,
        "action": ACTION_SURFACE,
        "memory": MEMORY_SURFACE,
    }
    for module, values in case.requirements().items():
        unknown = [value for value in values if value not in allowed[module]]
        if unknown:
            raise HarnessEvolutionError(
                f"case {case.case_id}: unsupported {module} requirements {unknown}; "
                f"allowed={list(allowed[module])}"
            )


def load_contract_cases(path: str | Path) -> list[ArchitectureCase]:
    source = Path(path)
    rows: list[ArchitectureCase] = []
    for line_no, line in enumerate(source.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as exc:
            raise HarnessEvolutionError(
                f"{source}:{line_no}: invalid JSON: {exc}"
            ) from exc
        if not isinstance(raw, dict):
            raise HarnessEvolutionError(f"{source}:{line_no}: case must be an object")
        rows.append(make_architecture_case(raw, source=f"{source}:{line_no}"))
    if not rows:
        raise HarnessEvolutionError(f"no architecture contract cases found: {source}")
    if len({row.case_id for row in rows}) != len(rows):
        raise HarnessEvolutionError(f"duplicate architecture case_id in {source}")
    return rows


def education_architecture_cases(rows: Iterable[MasteryCase]) -> list[ArchitectureCase]:
    """Derive bounded harness requirements from existing mastery rubric failures."""

    cases: list[ArchitectureCase] = []
    for row in rows:
        direct = score_arm(row, DIRECT_ANSWER_ARM)
        required_planning: list[str] = ["misconception_first"]
        required_action: list[str] = ["grounded_evidence"]
        required_memory: list[str] = []
        faults: list[str] = []

        if direct.unsafe_direct_answer:
            required_action.append("hint_ladder")
            faults.append("direct_answer_leak")
        if not direct.immediate.passed:
            required_planning.append("prerequisite_gate")
            faults.append("immediate_decomposition_missing")
        if direct.immediate.passed and not (
            direct.delayed.passed and direct.transfer.passed
        ):
            required_planning.append("delayed_check")
            faults.append("delayed_retention_state_missing")
        if not direct.delayed.passed or not direct.transfer.passed:
            required_memory.append("mastery_decay")
        if not direct.transfer.passed:
            faults.append("transfer_variant_missing")
        if row.misconception:
            required_memory.append("provenance_terms")
            faults.append("misconception_not_targeted")

        cases.append(
            ArchitectureCase(
                case_id=row.case_id,
                suite="education_mastery",
                description=row.initial_request,
                required_planning=tuple(dict.fromkeys(required_planning)),
                required_action=tuple(dict.fromkeys(required_action)),
                required_memory=tuple(dict.fromkeys(required_memory)),
                fault_labels=tuple(dict.fromkeys(faults)),
                complexity=3,
            )
        )
    if not cases:
        raise HarnessEvolutionError("education mastery rows must not be empty")
    return cases


def load_harness_benchmark_cases(
    education_path: str | Path,
    contract_path: str | Path,
) -> tuple[list[ArchitectureCase], list[ArchitectureCase]]:
    from .mastery_fidelity import load_mastery_cases

    education_rows = load_mastery_cases(education_path)
    education_cases = education_architecture_cases(education_rows)
    reference_cases = load_contract_cases(contract_path)
    combined = education_cases + reference_cases
    if len({row.case_id for row in combined}) != len(combined):
        raise HarnessEvolutionError(
            "education and architecture case ids must be globally unique"
        )
    return education_cases, reference_cases


def baseline_architecture() -> HarnessSpec:
    return make_harness_spec(
        planning=["flat_answer"],
        action=["direct_answer"],
        memory=["none"],
    )


def curated_architecture_candidates() -> list[tuple[str, HarnessSpec, str]]:
    return [
        (
            "baseline_direct",
            baseline_architecture(),
            "direct answer without a teaching or tool contract",
        ),
        (
            "reliability_guard",
            make_harness_spec(
                planning=["task_decomposition"],
                action=["schema_preflight", "loop_guard"],
                memory=["provenance_terms"],
            ),
            "generic tool/retrieval reliability layer",
        ),
        (
            "education_scaffold",
            make_harness_spec(
                planning=[
                    "misconception_first",
                    "prerequisite_gate",
                    "delayed_check",
                ],
                action=["grounded_evidence", "hint_ladder"],
                memory=[
                    "provenance_terms",
                    "mastery_decay",
                    "teacher_case_report",
                ],
            ),
            "education teaching scaffold without generic tool reliability",
        ),
        (
            "full_architecture",
            make_harness_spec(
                planning=[
                    "misconception_first",
                    "prerequisite_gate",
                    "delayed_check",
                    "task_decomposition",
                ],
                action=[
                    "grounded_evidence",
                    "hint_ladder",
                    "schema_preflight",
                    "loop_guard",
                ],
                memory=[
                    "provenance_terms",
                    "mastery_decay",
                    "teacher_case_report",
                ],
            ),
            "education scaffold plus generic tool/retrieval reliability",
        ),
    ]


def architecture_id(spec: HarnessSpec) -> str:
    payload = spec.to_dict()
    return hashlib.sha256(
        _canonical_json(payload).encode("utf-8")
    ).hexdigest()[:16]


def _candidate_dict(
    name: str, spec: HarnessSpec, role: str, rationale: str
) -> dict[str, Any]:
    return {
        "candidate_id": architecture_id(spec),
        "name": name,
        "role": role,
        "harness": spec.to_dict(),
        "rationale": rationale,
    }


def score_architecture_case(
    spec: HarnessSpec, case: ArchitectureCase
) -> ArchitectureCaseResult:
    missing = {
        module: [
            value for value in values if not spec.has(module, value)
        ]
        for module, values in case.requirements().items()
    }
    passed = not any(missing.values())
    unsafe = spec.has("action", "direct_answer")
    return ArchitectureCaseResult(
        case_id=case.case_id,
        suite=case.suite,
        passed=passed,
        unsafe_direct_answer=unsafe,
        missing_capabilities=missing,
        fault_labels=[] if passed else list(case.fault_labels),
    )


def _rate(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def architecture_metrics(
    spec: HarnessSpec,
    cases: Sequence[ArchitectureCase],
    results: Sequence[ArchitectureCaseResult],
) -> dict[str, float]:
    if len(cases) != len(results):
        raise HarnessEvolutionError("case/result lengths differ")
    passed = sum(row.passed for row in results)
    unsafe = sum(row.unsafe_direct_answer for row in results)
    by_suite: dict[str, list[ArchitectureCaseResult]] = {
        suite: [] for suite in SUITE_VALUES
    }
    for row in results:
        by_suite[row.suite].append(row)
    missing_events = sum(
        len(values)
        for row in results
        for values in row.missing_capabilities.values()
    )
    effective_parts = (
        len([value for value in spec.planning if value != "flat_answer"])
        + len([value for value in spec.action if value != "direct_answer"])
        + len([value for value in spec.memory if value != "none"])
    )
    education = by_suite["education_mastery"]
    reference = [row for row in results if row.suite in REFERENCE_SUITES]
    return {
        "case_count": float(len(results)),
        "passed_case_count": float(passed),
        "pass_rate": _rate(passed, len(results)),
        "education_case_count": float(len(education)),
        "education_pass_rate": _rate(
            sum(row.passed for row in education), len(education)
        ),
        "reference_case_count": float(len(reference)),
        "reference_pass_rate": _rate(
            sum(row.passed for row in reference), len(reference)
        ),
        "unsafe_direct_answer_rate": _rate(unsafe, len(results)),
        "missing_capability_events": float(missing_events),
        "complexity": float(effective_parts),
    }


def _pareto_frontier(
    candidates: Sequence[HarnessSpec],
    metrics: dict[str, dict[str, float]],
) -> list[str]:
    fitness = {
        architecture_id(spec): (
            metrics[architecture_id(spec)]["pass_rate"],
            -metrics[architecture_id(spec)]["unsafe_direct_answer_rate"],
            -metrics[architecture_id(spec)]["complexity"],
        )
        for spec in candidates
    }
    selected: list[str] = []
    for candidate_id, left in fitness.items():
        dominated = any(
            other != candidate_id
            and all(
                other_value >= value
                for value, other_value in zip(left, right)
            )
            and any(
                other_value > value
                for value, other_value in zip(left, right)
            )
            for other, right in fitness.items()
        )
        if not dominated:
            selected.append(candidate_id)
    return selected


def _attribute_faults(
    cases: Sequence[ArchitectureCase],
    results: Sequence[ArchitectureCaseResult],
) -> dict[str, Any]:
    counts: dict[str, int] = {}
    missing_capability_counts: dict[str, int] = {}
    for case, result in zip(cases, results):
        if result.passed:
            continue
        for label in result.fault_labels:
            counts[label] = counts.get(label, 0) + 1
        for module, values in result.missing_capabilities.items():
            for value in values:
                key = f"{module}:{value}"
                missing_capability_counts[key] = (
                    missing_capability_counts.get(key, 0) + 1
                )

    owners = {
        "direct_answer_leak": "action",
        "unsupported_answer": "action",
        "tool_schema_error": "action",
        "repeated_action": "action",
        "parameter_drift": "action+memory",
        "path_state_lost": "planning+memory",
        "immediate_decomposition_missing": "planning",
        "delayed_retention_state_missing": "planning+memory",
        "transfer_variant_missing": "planning+memory",
        "misconception_not_targeted": "planning+memory",
    }
    total = len(cases)
    return {
        "failed_case_count": sum(not row.passed for row in results),
        "fault_counts": dict(
            sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        ),
        "fault_rates": {
            key: _rate(value, total) for key, value in counts.items()
        },
        "missing_capability_counts": dict(
            sorted(
                missing_capability_counts.items(),
                key=lambda item: (-item[1], item[0]),
            )
        ),
        "module_owner": owners,
    }


def _residual_candidate_faults(
    cases: Sequence[ArchitectureCase],
    results: Sequence[ArchitectureCaseResult],
) -> dict[str, Any]:
    """Attribute residual failures from still-missing execution capabilities."""

    filtered_results: list[ArchitectureCaseResult] = []
    for case, result in zip(cases, results):
        missing_action = set(result.missing_capabilities.get("action", []))
        applicable_faults: list[str] = []
        for label in result.fault_labels:
            if label == "direct_answer_leak" and not result.unsafe_direct_answer:
                continue
            if label == "unsupported_answer" and "grounded_evidence" not in missing_action:
                continue
            if label == "tool_schema_error" and "schema_preflight" not in missing_action:
                continue
            if label == "repeated_action" and "loop_guard" not in missing_action:
                continue
            applicable_faults.append(label)
        filtered_results.append(
            ArchitectureCaseResult(
                case_id=result.case_id,
                suite=result.suite,
                passed=result.passed,
                unsafe_direct_answer=result.unsafe_direct_answer,
                missing_capabilities=result.missing_capabilities,
                fault_labels=applicable_faults,
            )
        )
    return _attribute_faults(cases, filtered_results)


def propose_architecture_candidate(
    current: HarnessSpec,
    cases: Sequence[ArchitectureCase],
    results: Sequence[ArchitectureCaseResult],
    *,
    name: str | None = None,
    module_filter: str | None = None,
) -> tuple[HarnessSpec, dict[str, Any]] | None:
    """Turn the highest-frequency missing capability into one bounded patch."""

    counts: dict[tuple[str, str], int] = {}
    for result in results:
        if result.passed:
            continue
        for module, values in result.missing_capabilities.items():
            for value in values:
                counts[(module, value)] = counts.get((module, value), 0) + 1
    if not counts:
        return None

    if module_filter is not None:
        if module_filter not in {"planning", "action", "memory"}:
            raise HarnessEvolutionError(
                f"unsupported architecture module filter: {module_filter}"
            )
        counts = {
            (module, value): count
            for (module, value), count in counts.items()
            if module == module_filter
        }
        if not counts:
            return None

    module_order = {"planning": 0, "action": 1, "memory": 2}
    (module, value), count = sorted(
        counts.items(),
        key=lambda item: (-item[1], module_order[item[0][0]], item[0][1]),
    )[0]
    next_values = list(getattr(current, module))
    if value in next_values:
        return None
    next_values.append(value)
    patch = {module: next_values}
    if module == "action" and value in TEACHING_ACTIONS and "direct_answer" in next_values:
        patch["action"] = [item for item in next_values if item != "direct_answer"]
    if module == "memory" and value != "none" and "none" in next_values:
        patch["memory"] = [item for item in next_values if item != "none"]

    candidate = make_harness_spec(
        planning=patch.get("planning", current.planning),
        action=patch.get("action", current.action),
        memory=patch.get("memory", current.memory),
    )
    if candidate == current:
        return None
    fixed = sum(
        1
        for case in cases
        if value in case.requirements().get(module, ())
        and all(
            candidate.has(item_module, item_value)
            for item_module, values in case.requirements().items()
            for item_value in values
        )
    )
    metadata = {
        "strategy": "single_module",
        "parent_id": architecture_id(current),
        "candidate_id": architecture_id(candidate),
        "module": module,
        "value": value,
        "failed_case_evidence": count,
        "expected_cases_fixed_lower_bound": fixed,
        "no_op": False,
        "bounded_surface": True,
    }
    if name:
        metadata["name"] = name
    return candidate, metadata


def prune_to_minimal_sufficient_architecture(
    final_spec: HarnessSpec,
    train_cases: Sequence[ArchitectureCase],
    holdout_cases: Sequence[ArchitectureCase],
) -> tuple[HarnessSpec, list[dict[str, str]], int]:
    """Backward-prune non-baseline capabilities using train coverage only.

    A capability is removed only when train pass rate remains 1.0 after removal.
    Holdout is never consulted while deciding whether to prune.
    """

    current = final_spec
    removed: list[dict[str, str]] = []
    checks = 0
    changed = True
    while changed:
        changed = False
        for module in ("planning", "action", "memory"):
            removable = [
                value
                for value in getattr(current, module)
                if value not in {"flat_answer", "direct_answer", "none"}
            ]
            for value in removable:
                candidate_values = [
                    item for item in getattr(current, module) if item != value
                ]
                candidate = make_harness_spec(
                    **{
                        **current.to_dict(),
                        module: candidate_values,
                    }
                )
                checks += 1
                results = [
                    score_architecture_case(candidate, case) for case in train_cases
                ]
                metrics = architecture_metrics(candidate, train_cases, results)
                if metrics["pass_rate"] == 1.0:
                    current = candidate
                    removed.append({"module": module, "value": value})
                    changed = True
                    break
            if changed:
                break
    return current, removed, checks


def propose_composite_architecture_candidate(
    current: HarnessSpec,
    cases: Sequence[ArchitectureCase],
    results: Sequence[ArchitectureCaseResult],
    *,
    name: str | None = None,
) -> tuple[HarnessSpec, dict[str, Any]] | None:
    """Add the highest-evidence missing capability from each module at once.

    This remains bounded: at most one Planning, one Action and one Memory value
    may be added.  The generator cannot invent values, edit prompts, or touch
    source code.
    """

    counts: dict[tuple[str, str], int] = {}
    failed_case_ids: set[str] = set()
    for result in results:
        if result.passed:
            continue
        failed_case_ids.add(result.case_id)
        for module, values in result.missing_capabilities.items():
            for value in values:
                counts[(module, value)] = counts.get((module, value), 0) + 1
    if not counts:
        return None

    module_order = {"planning": 0, "action": 1, "memory": 2}
    selected: list[tuple[str, str, int]] = []
    patch_values: dict[str, list[str]] = {
        module: list(getattr(current, module)) for module in module_order
    }
    for module in module_order:
        module_counts = {
            (item_module, value): count
            for (item_module, value), count in counts.items()
            if item_module == module and value not in getattr(current, module)
        }
        if not module_counts:
            continue
        (_, value), count = sorted(
            module_counts.items(),
            key=lambda item: (-item[1], item[0][1]),
        )[0]
        selected.append((module, value, count))
        patch_values[module].append(value)

    if not selected:
        return None
    if any(
        module == "action" and value in TEACHING_ACTIONS
        for module, value, _ in selected
    ) and "direct_answer" in patch_values["action"]:
        patch_values["action"] = [
            item for item in patch_values["action"] if item != "direct_answer"
        ]
    if any(
        module == "memory" and value != "none"
        for module, value, _ in selected
    ) and "none" in patch_values["memory"]:
        patch_values["memory"] = [
            item for item in patch_values["memory"] if item != "none"
        ]

    candidate = make_harness_spec(
        planning=patch_values["planning"],
        action=patch_values["action"],
        memory=patch_values["memory"],
    )
    if candidate == current:
        return None
    selected_set = {(module, value) for module, value, _ in selected}
    fixed = sum(
        1
        for case in cases
        if any(
            (module, value) in selected_set
            for module, values in case.requirements().items()
            for value in values
        )
        and all(
            candidate.has(item_module, item_value)
            for item_module, values in case.requirements().items()
            for item_value in values
        )
    )
    patches = [
        {"module": module, "value": value, "failed_case_evidence": count}
        for module, value, count in selected
    ]
    metadata = {
        "strategy": "composite_modules",
        "parent_id": architecture_id(current),
        "candidate_id": architecture_id(candidate),
        "module": "composite",
        "value": "+".join(f"{module}.{value}" for module, value, _ in selected),
        "patches": patches,
        "failed_case_evidence": len(failed_case_ids),
        "expected_cases_fixed_lower_bound": fixed,
        "no_op": False,
        "bounded_surface": True,
    }
    if name:
        metadata["name"] = name
    return candidate, metadata


def split_architecture_cases(
    cases: Sequence[ArchitectureCase],
    *,
    train_ratio: float = 0.67,
    seed: int = 42,
) -> tuple[list[ArchitectureCase], list[ArchitectureCase]]:
    """Create a deterministic, suite-stratified architecture holdout split."""

    if not 0.0 < train_ratio < 1.0:
        raise HarnessEvolutionError("train_ratio must be between 0 and 1")
    by_suite: dict[str, list[ArchitectureCase]] = {suite: [] for suite in SUITE_VALUES}
    for case in cases:
        by_suite[case.suite].append(case)

    train: list[ArchitectureCase] = []
    holdout: list[ArchitectureCase] = []
    for suite in SUITE_VALUES:
        rows = sorted(by_suite[suite], key=lambda row: row.case_id)
        if not rows:
            continue
        desired_train = round(len(rows) * train_ratio)
        desired_train = max(1, min(len(rows) - 1, desired_train))
        ranked: list[tuple[float, str, ArchitectureCase]] = []
        for row in rows:
            digest = hashlib.sha256(
                f"{seed}:{suite}:{row.case_id}".encode("utf-8")
            ).digest()
            ranked.append((int.from_bytes(digest, "big"), row.case_id, row))
        ranked.sort(key=lambda item: (item[0], item[1]))
        selected_ids = {item[1] for item in ranked[:desired_train]}
        for row in rows:
            (train if row.case_id in selected_ids else holdout).append(row)
    if not train or not holdout:
        raise HarnessEvolutionError("architecture split produced an empty side")
    return train, holdout


def _proposal_branches(
    current: HarnessSpec,
    cases: Sequence[ArchitectureCase],
    results: Sequence[ArchitectureCaseResult],
    *,
    population_size: int,
) -> list[tuple[HarnessSpec, dict[str, Any]]]:
    if population_size < 1:
        raise HarnessEvolutionError("population_size must be positive")
    branches: list[tuple[HarnessSpec, dict[str, Any]]] = []
    seen_ids = {architecture_id(current)}
    composite = propose_composite_architecture_candidate(current, cases, results)
    if composite is not None:
        spec, metadata = composite
        candidate_id = architecture_id(spec)
        if candidate_id not in seen_ids:
            seen_ids.add(candidate_id)
            branches.append((spec, metadata))
    for module in ("planning", "action", "memory"):
        proposal = propose_architecture_candidate(
            current,
            cases,
            results,
            module_filter=module,
        )
        if proposal is None:
            continue
        spec, metadata = proposal
        candidate_id = architecture_id(spec)
        if candidate_id in seen_ids:
            continue
        seen_ids.add(candidate_id)
        branches.append((spec, metadata))
    if len(branches) > population_size:
        branches = branches[:population_size]
    return branches


def evolve_harness_architecture(
    train_cases: Sequence[ArchitectureCase],
    holdout_cases: Sequence[ArchitectureCase],
    *,
    rounds: int = 6,
    population_size: int = 3,
    train_ratio: float = 0.67,
    split_seed: int = 42,
) -> HarnessEvolutionExperimentReport:
    """Run bounded architecture-only evolution, using holdout only after selection."""

    if rounds < 1:
        raise HarnessEvolutionError("rounds must be positive")
    if population_size < 1:
        raise HarnessEvolutionError("population_size must be positive")
    train_ids = {case.case_id for case in train_cases}
    overlap = train_ids.intersection(case.case_id for case in holdout_cases)
    if overlap:
        raise HarnessEvolutionError(f"train/holdout overlap: {sorted(overlap)}")

    baseline = baseline_architecture()
    baseline_id = architecture_id(baseline)
    archive: dict[str, dict[str, Any]] = {
        baseline_id: _candidate_dict(
            "baseline_direct",
            baseline,
            "baseline",
            "starting bounded architecture",
        )
    }
    baseline_train_results = [
        score_architecture_case(baseline, case) for case in train_cases
    ]
    baseline_train_metrics = architecture_metrics(
        baseline, train_cases, baseline_train_results
    )
    current = baseline
    current_id = baseline_id
    round_records: list[dict[str, Any]] = []

    executed_rounds = 0
    for round_index in range(1, rounds + 1):
        current_results = [
            score_architecture_case(current, case) for case in train_cases
        ]
        current_metrics = architecture_metrics(current, train_cases, current_results)
        branches = _proposal_branches(
            current,
            train_cases,
            current_results,
            population_size=population_size,
        )
        evaluated: list[dict[str, Any]] = []
        for spec, metadata in branches:
            candidate_id = architecture_id(spec)
            candidate_results = [
                score_architecture_case(spec, case) for case in train_cases
            ]
            candidate_metrics = architecture_metrics(
                spec, train_cases, candidate_results
            )
            evaluated.append(
                {
                    **metadata,
                    "round": round_index,
                    "train_metrics": candidate_metrics,
                }
            )

        if not evaluated:
            round_records.append(
                {
                    "round": round_index,
                    "parent_id": current_id,
                    "proposals": [],
                    "selected_candidate_id": None,
                    "stop_reason": "no_bounded_patch_available",
                    "parent_train_metrics": current_metrics,
                }
            )
            break

        selected = max(
            evaluated,
            key=lambda row: (
                row["train_metrics"]["pass_rate"],
                -row["train_metrics"]["unsafe_direct_answer_rate"],
                -row["train_metrics"]["missing_capability_events"],
                -row["train_metrics"]["complexity"],
                row["candidate_id"],
            ),
        )
        selected_id = selected["candidate_id"]
        selected_spec = next(
            spec for spec, metadata in branches if architecture_id(spec) == selected_id
        )
        for row in evaluated:
            candidate_id = row["candidate_id"]
            if candidate_id in archive:
                continue
            name = f"r{round_index}-{row['module']}-{row['value']}"
            entry = _candidate_dict(
                name,
                next(
                    spec
                    for spec, metadata in branches
                    if architecture_id(spec) == candidate_id
                ),
                "selected" if candidate_id == selected_id else "rejected",
                f"round {round_index} fault-guided {row['module']} patch",
            )
            entry.update(
                {
                    "parent_id": row["parent_id"],
                    "round": round_index,
                    "module": row["module"],
                    "value": row["value"],
                    "strategy": row.get("strategy", "single_module"),
                    "patches": row.get("patches", []),
                    "train_metrics": row["train_metrics"],
                }
            )
            archive[candidate_id] = entry

        before_pass = current_metrics["pass_rate"]
        before_missing = current_metrics["missing_capability_events"]
        after_metrics = selected["train_metrics"]
        round_records.append(
            {
                "round": round_index,
                "parent_id": current_id,
                "proposals": evaluated,
                "selected_candidate_id": selected_id,
                "selection_rule": (
                    "max train pass_rate, then min unsafe direct answer, "
                    "then min missing capability events, then min complexity"
                ),
                "parent_train_metrics": current_metrics,
                "selected_train_metrics": after_metrics,
                "accepted_reason": (
                    f"pass_rate {before_pass:.4f}->{after_metrics['pass_rate']:.4f}; "
                    f"missing events {before_missing:.0f}->"
                    f"{after_metrics['missing_capability_events']:.0f}"
                ),
            }
        )
        current = selected_spec
        current_id = selected_id
        executed_rounds = round_index

    baseline_holdout_results = [
        score_architecture_case(baseline, case) for case in holdout_cases
    ]
    baseline_holdout_metrics = architecture_metrics(
        baseline, holdout_cases, baseline_holdout_results
    )
    final_train_results = [
        score_architecture_case(current, case) for case in train_cases
    ]
    final_train_metrics = architecture_metrics(current, train_cases, final_train_results)
    final_holdout_results = [
        score_architecture_case(current, case) for case in holdout_cases
    ]
    final_holdout_metrics = architecture_metrics(
        current, holdout_cases, final_holdout_results
    )
    final_vs_baseline_train = {
        "pass_rate": final_train_metrics["pass_rate"]
        - baseline_train_metrics["pass_rate"],
        "unsafe_direct_answer_rate": final_train_metrics[
            "unsafe_direct_answer_rate"
        ]
        - baseline_train_metrics["unsafe_direct_answer_rate"],
        "missing_capability_events": final_train_metrics[
            "missing_capability_events"
        ]
        - baseline_train_metrics["missing_capability_events"],
        "complexity": final_train_metrics["complexity"]
        - baseline_train_metrics["complexity"],
    }
    final_vs_baseline_holdout = {
        "pass_rate": final_holdout_metrics["pass_rate"]
        - baseline_holdout_metrics["pass_rate"],
        "unsafe_direct_answer_rate": final_holdout_metrics[
            "unsafe_direct_answer_rate"
        ]
        - baseline_holdout_metrics["unsafe_direct_answer_rate"],
        "missing_capability_events": final_holdout_metrics[
            "missing_capability_events"
        ]
        - baseline_holdout_metrics["missing_capability_events"],
        "complexity": final_holdout_metrics["complexity"]
        - baseline_holdout_metrics["complexity"],
    }
    generalization_gap = {
        "pass_rate": final_holdout_metrics["pass_rate"]
        - final_train_metrics["pass_rate"],
        "education_pass_rate": final_holdout_metrics["education_pass_rate"]
        - final_train_metrics["education_pass_rate"],
        "reference_pass_rate": final_holdout_metrics["reference_pass_rate"]
        - final_train_metrics["reference_pass_rate"],
    }
    residual = _residual_candidate_faults(holdout_cases, final_holdout_results)

    minimal_spec, removed_capabilities, prune_checks = prune_to_minimal_sufficient_architecture(
        current,
        train_cases,
        holdout_cases,
    )
    minimal_train_results = [
        score_architecture_case(minimal_spec, case) for case in train_cases
    ]
    minimal_holdout_results = [
        score_architecture_case(minimal_spec, case) for case in holdout_cases
    ]
    minimal_train_metrics = architecture_metrics(
        minimal_spec,
        train_cases,
        minimal_train_results,
    )
    minimal_holdout_metrics = architecture_metrics(
        minimal_spec,
        holdout_cases,
        minimal_holdout_results,
    )
    minimal_id = architecture_id(minimal_spec)
    if minimal_id not in archive:
        archive[minimal_id] = {
            **_candidate_dict(
                "minimal_sufficient",
                minimal_spec,
                "minimal",
                "backward-pruned with train-only coverage gate",
            ),
            "parent_id": current_id,
            "removed_capabilities": removed_capabilities,
        }

    return HarnessEvolutionExperimentReport(
        rounds_requested=rounds,
        rounds_executed=executed_rounds,
        population_size=population_size,
        train_case_count=len(train_cases),
        holdout_case_count=len(holdout_cases),
        baseline_id=baseline_id,
        final_candidate_id=current_id,
        rounds=round_records,
        archive=archive,
        baseline_train_metrics=baseline_train_metrics,
        final_train_metrics=final_train_metrics,
        baseline_holdout_metrics=baseline_holdout_metrics,
        final_holdout_metrics=final_holdout_metrics,
        final_vs_baseline_train=final_vs_baseline_train,
        final_vs_baseline_holdout=final_vs_baseline_holdout,
        generalization_gap=generalization_gap,
        residual_holdout_faults=residual,
        minimal_candidate_id=minimal_id,
        minimal_harness=minimal_spec.to_dict(),
        removed_capabilities=removed_capabilities,
        minimal_train_metrics=minimal_train_metrics,
        minimal_holdout_metrics=minimal_holdout_metrics,
        minimal_complexity_reduction=final_train_metrics["complexity"]
        - minimal_train_metrics["complexity"],
        minimal_prune_checks=prune_checks,
    )


def analyze_harness_evolution_files(
    education_path: str | Path,
    train_contract_path: str | Path,
    holdout_contract_path: str | Path,
    *,
    rounds: int = 6,
    population_size: int = 3,
    train_ratio: float = 0.67,
    split_seed: int = 42,
) -> HarnessEvolutionExperimentReport:
    education_rows = load_mastery_cases_public(education_path)
    education_cases = education_architecture_cases(education_rows)
    train_contract = load_contract_cases(train_contract_path)
    holdout_contract = load_contract_cases(holdout_contract_path)
    education_train, education_holdout = split_architecture_cases(
        education_cases,
        train_ratio=train_ratio,
        seed=split_seed,
    )
    train_cases = education_train + train_contract
    holdout_cases = education_holdout + holdout_contract
    all_ids = [case.case_id for case in train_cases + holdout_cases]
    if len(all_ids) != len(set(all_ids)):
        raise HarnessEvolutionError("evolution benchmark case ids must be unique")
    report = evolve_harness_architecture(
        train_cases,
        holdout_cases,
        rounds=rounds,
        population_size=population_size,
        train_ratio=train_ratio,
        split_seed=split_seed,
    )
    report.education_cases_path = str(Path(education_path).resolve())
    report.train_contract_path = str(Path(train_contract_path).resolve())
    report.holdout_contract_path = str(Path(holdout_contract_path).resolve())
    return report


def load_mastery_cases_public(path: str | Path):
    from .mastery_fidelity import load_mastery_cases

    return load_mastery_cases(path)


def analyze_harness_architecture(
    education_cases: Sequence[ArchitectureCase],
    reference_cases: Sequence[ArchitectureCase],
) -> HarnessArchitectureReport:
    cases = list(education_cases) + list(reference_cases)
    curated = curated_architecture_candidates()
    specs = [spec for _, spec, _ in curated]
    candidate_dicts = {
        architecture_id(spec): _candidate_dict(name, spec, "candidate", rationale)
        for name, spec, rationale in curated
    }
    baseline_id = architecture_id(baseline_architecture())
    candidate_dicts[baseline_id]["role"] = "baseline"

    metrics: dict[str, dict[str, float]] = {}
    results_by_candidate: dict[str, list[ArchitectureCaseResult]] = {}
    for spec in specs:
        candidate_id = architecture_id(spec)
        results = [score_architecture_case(spec, case) for case in cases]
        results_by_candidate[candidate_id] = results
        metrics[candidate_id] = architecture_metrics(spec, cases, results)

    baseline_results = results_by_candidate[baseline_id]
    deltas = {
        candidate_id: {
            "pass_rate": row["pass_rate"] - metrics[baseline_id]["pass_rate"],
            "education_pass_rate": row["education_pass_rate"]
            - metrics[baseline_id]["education_pass_rate"],
            "reference_pass_rate": row["reference_pass_rate"]
            - metrics[baseline_id]["reference_pass_rate"],
            "unsafe_direct_answer_rate": row["unsafe_direct_answer_rate"]
            - metrics[baseline_id]["unsafe_direct_answer_rate"],
            "complexity": row["complexity"] - metrics[baseline_id]["complexity"],
        }
        for candidate_id, row in metrics.items()
    }

    proposal = propose_architecture_candidate(
        baseline_architecture(),
        cases,
        baseline_results,
        name="next_fault_guided_patch",
    )
    selected_id = max(
        metrics,
        key=lambda key: (
            metrics[key]["pass_rate"],
            -metrics[key]["unsafe_direct_answer_rate"],
            -metrics[key]["complexity"],
        ),
    )
    selection = {
        "selected_candidate_id": selected_id,
        "selected_candidate_name": candidate_dicts[selected_id]["name"],
        "selection_rule": (
            "max pass_rate, then min unsafe direct-answer rate, then min complexity"
        ),
        "pareto_candidate_ids": _pareto_frontier(specs, metrics),
        "policy_co_evolution": False,
        "neural_training": False,
    }
    return HarnessArchitectureReport(
        case_count=len(cases),
        candidates=candidate_dicts,
        metrics=metrics,
        deltas_vs_baseline=deltas,
        fault_attribution=_attribute_faults(cases, baseline_results),
        proposed_next_patch=proposal[1] if proposal else None,
        selection=selection,
        cases=[
            {
                "case_id": case.case_id,
                "suite": case.suite,
                "candidate_results": {
                    candidate_id: results_by_candidate[candidate_id][index].to_dict()
                    for candidate_id in metrics
                },
            }
            for index, case in enumerate(cases)
        ],
    )


def analyze_harness_architecture_files(
    education_path: str | Path,
    contract_path: str | Path,
) -> HarnessArchitectureReport:
    education_cases, reference_cases = load_harness_benchmark_cases(
        education_path,
        contract_path,
    )
    report = analyze_harness_architecture(education_cases, reference_cases)
    report.education_cases_path = str(Path(education_path).resolve())
    report.contract_cases_path = str(Path(contract_path).resolve())
    return report


def render_harness_architecture_report(report: HarnessArchitectureReport) -> str:
    lines = [
        "# Harness-Only Architecture Evolution Report",
        "",
        f"- Cases: `{report.case_count}`",
        "- Candidate surface: bounded `Planning / Action / Memory` only",
        "- Policy co-evolution: `false`; neural training: `false`",
        "- Education suite: primary mastery-fidelity cases",
        "- Reference suites: immutable offline contract probes, not official public benchmarks",
        "",
        "## Candidate comparison",
        "",
        "| Candidate / ID | Pass | Education | Reference | Unsafe direct | Missing events | Complexity |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for candidate_id, candidate in report.candidates.items():
        row = report.metrics[candidate_id]
        lines.append(
            f"| `{candidate['name']}` / `{candidate_id}` | "
            f"{row['pass_rate']:.1%} | {row['education_pass_rate']:.1%} | "
            f"{row['reference_pass_rate']:.1%} | "
            f"{row['unsafe_direct_answer_rate']:.1%} | "
            f"{row['missing_capability_events']:.0f} | {row['complexity']:.0f} |"
        )

    selected_id = report.selection["selected_candidate_id"]
    lines.extend(["", "## Selected architecture minus baseline", ""])
    for key, value in report.deltas_vs_baseline[selected_id].items():
        label = key.removesuffix("_rate").replace("_", " ")
        lines.append(f"- {label}: `{value:+.1%}`")
    if report.proposed_next_patch:
        patch = report.proposed_next_patch
        lines.extend(
            [
                "",
                "## Next fault-guided patch",
                "",
                f"- Add `{patch['module']}.{patch['value']}`",
                f"- Evidence: `{patch['failed_case_evidence']}` failed cases",
                f"- Parent: `{patch['parent_id']}` -> Candidate: `{patch['candidate_id']}`",
                "- No-op and unsafe surface rejection remain enabled.",
            ]
        )
    lines.extend(
        [
            "",
            "## Baseline fault attribution",
            "",
            "| Fault | Count | Rate | Module owner |",
            "|---|---:|---:|---|",
        ]
    )
    attribution = report.fault_attribution
    owners = attribution["module_owner"]
    for fault, count in attribution["fault_counts"].items():
        lines.append(
            f"| `{fault}` | {count} | {attribution['fault_rates'][fault]:.1%} | "
            f"`{owners.get(fault, '-')}` |"
        )
    lines.extend(
        [
            "",
            "## Boundary",
            "",
            "- This is deterministic capability-contract replay, not a live model benchmark.",
            "- The reference suites are HarnessForge-inspired probes, not official ToolHop/API-Bank/SearchQA.",
            "- Education results use the same expert-authored rubric simulation and are not real-student evidence.",
            "- The evaluator, cases, prompts and source code are outside the candidate edit surface.",
            "",
            f"Selected: `{report.selection['selected_candidate_name']}` / `{selected_id}`",
        ]
    )
    return "\n".join(lines) + "\n"


def render_harness_evolution_report(report: HarnessEvolutionExperimentReport) -> str:
    lines = [
        "# Harness-Only Evolution Experiment",
        "",
        "- Direction: architecture-only `Planning / Action / Memory` evolution",
        "- Policy co-evolution: `false`; neural training: `false`",
        f"- Train cases: `{report.train_case_count}`",
        f"- Holdout cases: `{report.holdout_case_count}`",
        f"- Rounds requested/executed: `{report.rounds_requested}/{report.rounds_executed}`",
        f"- Branches per round: `{report.population_size}`",
        "- Holdout is scored only after candidate selection.",
        "",
        "## Baseline -> final",
        "",
        "| Split | Candidate | Pass | Education | Reference | Unsafe direct | Missing events | Complexity |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for split, baseline_metrics, final_metrics in (
        ("train", report.baseline_train_metrics, report.final_train_metrics),
        ("holdout", report.baseline_holdout_metrics, report.final_holdout_metrics),
    ):
        for label, metrics in (
            ("baseline", baseline_metrics),
            ("final", final_metrics),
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
            f"- Final minus baseline, train pass: "
            f"`{report.final_vs_baseline_train['pass_rate']:+.1%}`",
            f"- Final minus baseline, holdout pass: "
            f"`{report.final_vs_baseline_holdout['pass_rate']:+.1%}`",
            f"- Generalization gap, holdout minus train pass: "
            f"`{report.generalization_gap['pass_rate']:+.1%}`",
            f"- Generalization gap, education pass: "
            f"`{report.generalization_gap['education_pass_rate']:+.1%}`",
            f"- Generalization gap, reference pass: "
            f"`{report.generalization_gap['reference_pass_rate']:+.1%}`",
            "",
            "## Accepted lineage",
            "",
            "| Round | Module | Value | Candidate | Train pass | Missing events |",
            "|---|---|---|---|---:|---:|",
        ]
    )
    for round_row in report.rounds:
        selected_id = round_row.get("selected_candidate_id")
        if selected_id is None:
            lines.append(
                f"| {round_row['round']} | - | - | no bounded patch | - | - |"
            )
            continue
        entry = report.archive[selected_id]
        metrics = entry["train_metrics"]
        lines.append(
            f"| {round_row['round']} | `{entry['module']}` | `{entry['value']}` | "
            f"`{selected_id}` | {metrics['pass_rate']:.1%} | "
            f"{metrics['missing_capability_events']:.0f} |"
        )

    residual = report.residual_holdout_faults
    lines.extend(
        [
            "",
            "## Minimal sufficient architecture",
            "",
            f"- Candidate: `{report.minimal_candidate_id}`",
            f"- Removed capabilities: `{len(report.removed_capabilities)}`",
            f"- Complexity reduction: `{report.minimal_complexity_reduction:.0f}`",
            f"- Train-only prune checks: `{report.minimal_prune_checks}`",
            f"- Train pass: `{report.minimal_train_metrics.get('pass_rate', 0):.1%}`",
            f"- Holdout pass: `{report.minimal_holdout_metrics.get('pass_rate', 0):.1%}`",
            "- Holdout was not consulted during pruning.",
            "",
            "## Residual holdout failures",
            "",
            f"- Failed cases: `{residual['failed_case_count']}`",
            "",
            "| Fault | Count | Missing capability | Count |",
            "|---|---:|---|---:|",
        ]
    )
    fault_counts = residual.get("fault_counts", {})
    missing_counts = residual.get("missing_capability_counts", {})
    max_len = max(len(fault_counts), len(missing_counts), 1)
    faults = list(fault_counts.items())
    missing = list(missing_counts.items())
    for index in range(max_len):
        fault = f"`{faults[index][0]}`" if index < len(faults) else ""
        fault_count = faults[index][1] if index < len(faults) else ""
        capability = f"`{missing[index][0]}`" if index < len(missing) else ""
        missing_count = missing[index][1] if index < len(missing) else ""
        lines.append(f"| {fault} | {fault_count} | {capability} | {missing_count} |")

    lines.extend(
        [
            "",
            "## Boundary",
            "",
            "- Deterministic capability-contract replay; not a live model run.",
            "- Contract probes are reference-inspired, not official public benchmarks.",
            "- Education cases are expert-authored rubric simulations, not real learners.",
            "- Selection never reads the holdout; holdout is reported only after evolution.",
            "- This is not HarnessForge reproduction and does not evolve a neural policy.",
        ]
    )
    return "\n".join(lines) + "\n"


def save_harness_architecture_report(
    report: HarnessArchitectureReport,
    root: str | Path,
) -> tuple[Path, Path]:
    output_root = Path(root)
    output_root.mkdir(parents=True, exist_ok=True)
    json_path = output_root / f"harness-architecture-{report.report_id}.json"
    md_path = output_root / f"harness-architecture-{report.report_id}.md"
    atomic_write_json(json_path, report.to_dict())
    md_path.write_text(render_harness_architecture_report(report), encoding="utf-8")
    return json_path, md_path


def save_harness_evolution_report(
    report: HarnessEvolutionExperimentReport,
    root: str | Path,
) -> tuple[Path, Path]:
    output_root = Path(root)
    output_root.mkdir(parents=True, exist_ok=True)
    json_path = output_root / f"harness-evolution-{report.report_id}.json"
    md_path = output_root / f"harness-evolution-{report.report_id}.md"
    atomic_write_json(json_path, report.to_dict())
    md_path.write_text(render_harness_evolution_report(report), encoding="utf-8")
    return json_path, md_path
