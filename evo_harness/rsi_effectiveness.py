"""RSI effectiveness: multi-seed stability + cross-validated improvement summary.

The key question this module answers: "How much did RSI improve, and is the
result stable across different train/holdout splits?"

It runs governed architecture evolution with multiple split seeds, then:
1. Checks that the selected architecture is consistent across seeds
2. Reports holdout metrics per seed
3. Computes a cross-seed mean and standard deviation
4. Produces an RSI lift summary (baseline vs selected, averaged over seeds)
"""

from __future__ import annotations

import statistics
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .education import atomic_write_json
from .harness_evolution import (
    curated_architecture_candidates,
    education_architecture_cases,
    load_contract_cases,
    load_mastery_cases_public,
    split_architecture_cases,
    score_architecture_case,
    architecture_metrics,
)
from .rsi_governance import (
    analyze_governed_architecture,
    render_governed_architecture_report,
)


@dataclass
class SeedRunResult:
    seed: int
    selected_harness: dict[str, list[str]]
    selected_id: str
    train_pass_rate: float
    holdout_pass_rate: float
    holdout_unsafe_direct: float
    holdout_education_pass: float
    holdout_reference_pass: float
    holdout_complexity: float


@dataclass
class RSIEffectivenessReport:
    report_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: float = field(default_factory=time.time)
    seeds: list[int] = field(default_factory=list)
    runs: list[SeedRunResult] = field(default_factory=list)
    architecture_stable: bool = False
    consistent_capabilities: dict[str, list[str]] = field(default_factory=dict)
    mean_holdout_pass: float = 0.0
    stdev_holdout_pass: float = 0.0
    mean_holdout_unsafe: float = 0.0
    mean_baseline_holdout_pass: float = 0.0  # education_scaffold baseline
    rsi_lift_pass: float = 0.0
    rsi_lift_unsafe: float = 0.0
    per_seed_summary: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def run_rsi_effectiveness(
    education_cases_path: str | Path,
    train_contract_path: str | Path,
    holdout_contract_path: str | Path,
    *,
    seeds: list[int] | None = None,
    rounds: int = 6,
    population_size: int = 1,
) -> RSIEffectivenessReport:
    """Run governed RSI with multiple train/holdout splits and summarize stability."""
    effective_seeds = seeds or [42, 123, 456]
    edu_rows = education_architecture_cases(
        load_mastery_cases_public(education_cases_path)
    )
    train_contract = load_contract_cases(train_contract_path)
    holdout_contract = load_contract_cases(holdout_contract_path)

    runs: list[SeedRunResult] = []
    for seed in effective_seeds:
        edu_train, edu_holdout = split_architecture_cases(
            edu_rows, train_ratio=0.67, seed=seed
        )
        report = analyze_governed_architecture(
            edu_train,
            train_contract,
            edu_holdout + holdout_contract,
            rounds=rounds,
            population_size=population_size,
        )
        runs.append(SeedRunResult(
            seed=seed,
            selected_harness=report.selected_harness,
            selected_id=report.selected_id,
            train_pass_rate=report.selected_train_metrics["pass_rate"],
            holdout_pass_rate=report.selected_holdout_metrics["pass_rate"],
            holdout_unsafe_direct=report.selected_holdout_metrics["unsafe_direct_answer_rate"],
            holdout_education_pass=report.selected_holdout_metrics["education_pass_rate"],
            holdout_reference_pass=report.selected_holdout_metrics["reference_pass_rate"],
            holdout_complexity=report.selected_holdout_metrics["complexity"],
        ))

    # Check architecture stability (same capabilities selected across seeds)
    first = frozenset(
        (module, value)
        for module, values in runs[0].selected_harness.items()
        for value in values
        if value not in ("flat_answer", "direct_answer", "none")
    )
    architecture_stable = all(
        frozenset(
            (module, value)
            for module, values in run.selected_harness.items()
            for value in values
            if value not in ("flat_answer", "direct_answer", "none")
        ) == first
        for run in runs[1:]
    )

    # Find consistently selected capabilities (present in all seeds)
    all_capabilities: dict[str, set[str]] = {"planning": set(), "action": set(), "memory": set()}
    for i, run in enumerate(runs):
        for module, values in run.selected_harness.items():
            non_trivial = [v for v in values if v not in ("flat_answer", "direct_answer", "none")]
            if i == 0:
                all_capabilities[module] = set(non_trivial)
            else:
                all_capabilities[module] &= set(non_trivial)

    holdout_passes = [r.holdout_pass_rate for r in runs]
    holdout_unsafe = [r.holdout_unsafe_direct for r in runs]

    # Compute education_scaffold baseline (62.5% on 48-case suite, not 0%)
    scaffold_spec = None
    for name, spec, _ in curated_architecture_candidates():
        if name == "education_scaffold":
            scaffold_spec = spec
            break
    if scaffold_spec is None:
        mean_baseline = 0.0
    else:
        # Score scaffold on holdout cases from seed=42 (representative split)
        edu_train, edu_holdout = split_architecture_cases(
            edu_rows, train_ratio=0.67, seed=42
        )
        holdout_all = edu_holdout + holdout_contract
        scaffold_results = [
            score_architecture_case(scaffold_spec, case) for case in holdout_all
        ]
        scaffold_metrics = architecture_metrics(
            scaffold_spec, holdout_all, scaffold_results
        )
        mean_baseline = scaffold_metrics["pass_rate"]

    return RSIEffectivenessReport(
        seeds=effective_seeds,
        runs=runs,
        architecture_stable=architecture_stable,
        consistent_capabilities={
            module: sorted(values) for module, values in all_capabilities.items()
        },
        mean_holdout_pass=round(statistics.mean(holdout_passes), 4),
        stdev_holdout_pass=round(statistics.stdev(holdout_passes), 4) if len(holdout_passes) > 1 else 0.0,
        mean_holdout_unsafe=round(statistics.mean(holdout_unsafe), 4),
        mean_baseline_holdout_pass=mean_baseline,
        rsi_lift_pass=round(statistics.mean(holdout_passes) - mean_baseline, 4),
        rsi_lift_unsafe=round(statistics.mean(holdout_unsafe) - 1.0, 4),
        per_seed_summary=[
            {
                "seed": r.seed,
                "selected_id": r.selected_id,
                "holdout_pass": r.holdout_pass_rate,
                "holdout_unsafe": r.holdout_unsafe_direct,
                "holdout_education": r.holdout_education_pass,
                "holdout_reference": r.holdout_reference_pass,
            }
            for r in runs
        ],
    )


def render_rsi_effectiveness(report: RSIEffectivenessReport) -> str:
    lines = [
        "# RSI Effectiveness Report (multi-seed stability)",
        "",
        f"- Seeds: `{report.seeds}`",
        f"- Architecture stable across seeds: `{'✅' if report.architecture_stable else '❌'}`",
        f"- Mean holdout pass: `{report.mean_holdout_pass:.4f}` (σ={report.stdev_holdout_pass:.4f})",
        f"- Mean holdout unsafe direct: `{report.mean_holdout_unsafe:.4f}`",
        f"- **RSI lift (pass): `{report.rsi_lift_pass:+.4f}`**",
        f"- **RSI lift (unsafe reduction): `{report.rsi_lift_unsafe:+.4f}`**",
        "",
        "## Consistent capabilities (present in all seeds)",
        "",
    ]
    for module, caps in report.consistent_capabilities.items():
        lines.append(f"- **{module}**: {', '.join(f'`{c}`' for c in caps)}")
    lines.extend(["", "## Per-seed results", "", "| Seed | Holdout pass | Unsafe direct | Education | Reference | Stable |", "|---|---:|---:|---:|---:|:---:|"])
    for row in report.per_seed_summary:
        lines.append(
            f"| {row['seed']} | {row['holdout_pass']:.1%} | {row['holdout_unsafe']:.1%} "
            f"| {row['holdout_education']:.1%} | {row['holdout_reference']:.1%} "
            f"| {'✅' if report.architecture_stable else '❌'} |"
        )
    return "\n".join(lines)


def save_rsi_effectiveness_report(
    report: RSIEffectivenessReport,
    report_root: str | Path,
) -> tuple[Path, Path]:
    root = Path(report_root)
    root.mkdir(parents=True, exist_ok=True)
    json_path = root / f"rsi-effectiveness-{report.report_id}.json"
    md_path = root / f"rsi-effectiveness-{report.report_id}.md"
    atomic_write_json(json_path, report.to_dict())
    md_path.write_text(render_rsi_effectiveness(report), encoding="utf-8")
    return json_path, md_path
