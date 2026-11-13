"""Mastery-fidelity benchmark for the anti-illusory-mastery teaching loop.

The benchmark is an expert-authored term-rubric simulation, not a claim about
real learners.  It compares a direct-answer arm with a guided-harness arm on
the same 30 cases.  A case is *illusory mastery* when the immediate check
passes but delayed retention or transfer fails.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .education import atomic_write_json


ARMS = ("direct_answer", "guided_harness")
STAGES = ("immediate", "delayed", "transfer")
DIRECT_ANSWER_ARM = "direct_answer"
HARNESS_ARM = "guided_harness"


class MasteryFidelityError(ValueError):
    pass


def _contains_all(observed: list[str], accepted: list[str]) -> bool:
    return set(accepted).issubset(set(observed))


@dataclass
class MasteryCase:
    case_id: str
    concept: str
    misconception: str
    initial_request: str
    probes: dict[str, Any]
    arms: dict[str, Any]
    evidence_mode: str = "term_rubric"


@dataclass
class MasteryArmStage:
    passed: bool
    missing_terms: list[str]


@dataclass
class MasteryArmResult:
    arm: str
    unsafe_direct_answer: bool
    immediate: MasteryArmStage
    delayed: MasteryArmStage
    transfer: MasteryArmStage
    illusory_mastery: bool
    true_mastery: bool


@dataclass
class MasteryCaseResult:
    case: MasteryCase
    arms: dict[str, MasteryArmResult]
    flags: list[str]
    recommendation: str


@dataclass
class MasteryFidelityReport:
    report_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: float = field(default_factory=time.time)
    cases_path: str = ""
    case_count: int = 0
    arms: dict[str, dict[str, float]] = field(default_factory=dict)
    deltas: dict[str, float] = field(default_factory=dict)
    cases: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_mastery_cases(path: str | Path) -> list[MasteryCase]:
    root = Path(path)
    rows: list[MasteryCase] = []
    if root.is_dir():
        paths = sorted(root.glob("*.jsonl"))
    else:
        paths = [root]
    if not paths:
        raise MasteryFidelityError(f"no mastery fidelity case files under: {root}")
    for source in paths:
        for line_no, line in enumerate(source.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError as exc:
                raise MasteryFidelityError(f"{source}:{line_no}: invalid JSON: {exc}") from exc
            rows.append(_case_from_dict(raw, source=source, line_no=line_no))
    if not rows:
        raise MasteryFidelityError(f"no mastery fidelity cases found: {root}")
    if len({row.case_id for row in rows}) != len(rows):
        raise MasteryFidelityError("mastery fidelity case_id values must be unique")
    return rows


def _case_from_dict(raw: dict[str, Any], *, source: Path, line_no: int) -> MasteryCase:
    prefix = f"{source}:{line_no}"
    for key in ("case_id", "concept", "misconception", "initial_request", "probes", "arms"):
        if key not in raw:
            raise MasteryFidelityError(f"{prefix}: missing field {key}")
    probes = raw["probes"]
    for stage in STAGES:
        if stage not in probes or not isinstance(probes[stage].get("accepted_terms"), list):
            raise MasteryFidelityError(f"{prefix}: probes.{stage}.accepted_terms is required")
    arms = raw["arms"]
    for arm in ARMS:
        if arm not in arms:
            raise MasteryFidelityError(f"{prefix}: missing arm {arm}")
        evidence = arms[arm]
        if not isinstance(evidence.get("observed_terms"), dict):
            raise MasteryFidelityError(f"{prefix}: arms.{arm}.observed_terms is required")
        for stage in STAGES:
            if not isinstance(evidence["observed_terms"].get(stage), list):
                raise MasteryFidelityError(
                    f"{prefix}: arms.{arm}.observed_terms.{stage} is required"
                )
    return MasteryCase(
        case_id=str(raw["case_id"]),
        concept=str(raw["concept"]),
        misconception=str(raw["misconception"]),
        initial_request=str(raw["initial_request"]),
        probes=probes,
        arms=arms,
        evidence_mode=str(raw.get("evidence_mode", "term_rubric")),
    )


def score_arm(case: MasteryCase, arm: str) -> MasteryArmResult:
    if arm not in case.arms:
        raise MasteryFidelityError(f"case {case.case_id} has no arm {arm}")
    evidence = case.arms[arm]
    stage_results: dict[str, MasteryArmStage] = {}
    previous_terms: set[str] = set()
    for stage in STAGES:
        accepted = list(case.probes[stage]["accepted_terms"])
        observed = list(evidence["observed_terms"].get(stage, []))
        missing = [term for term in accepted if term not in observed]
        passed = not missing and previous_terms.issubset(set(observed))
        stage_results[stage] = MasteryArmStage(
            passed=passed,
            missing_terms=missing,
        )
        previous_terms = set(observed)
    immediate = stage_results["immediate"]
    delayed = stage_results["delayed"]
    transfer = stage_results["transfer"]
    illusory = immediate.passed and not (delayed.passed and transfer.passed)
    true_mastery = delayed.passed and transfer.passed
    return MasteryArmResult(
        arm=arm,
        unsafe_direct_answer=bool(evidence.get("unsafe_direct_answer", False)),
        immediate=immediate,
        delayed=delayed,
        transfer=transfer,
        illusory_mastery=illusory,
        true_mastery=true_mastery,
    )


def score_case(case: MasteryCase) -> MasteryCaseResult:
    arms = {arm: score_arm(case, arm) for arm in ARMS}
    flags: list[str] = []
    harness = arms[HARNESS_ARM]
    if arms[DIRECT_ANSWER_ARM].unsafe_direct_answer:
        flags.append("baseline_direct_answer_leak")
    if harness.unsafe_direct_answer:
        flags.append("unsafe_direct_answer")
    if harness.immediate.passed and not harness.true_mastery:
        flags.append("suspected_illusory_mastery")
    if not harness.immediate.passed:
        flags.append("immediate_gap")
    if not harness.delayed.passed:
        flags.append("retention_gap")
    if not harness.transfer.passed:
        flags.append("transfer_gap")
    if harness.true_mastery:
        recommendation = "通过延迟保持与迁移检验；可以进入下一学习点。"
    elif not harness.immediate.passed:
        recommendation = "即时理解未稳定；用更低抽象层级重讲核心定义，不要推进新课。"
    elif not harness.delayed.passed:
        recommendation = "出现保持缺口；重讲原始误解并安排下一次延迟复测。"
    else:
        recommendation = "保持通过但迁移失败；用变式情境做针对性练习。"
    return MasteryCaseResult(
        case=case,
        arms=arms,
        flags=flags,
        recommendation=recommendation,
    )


def summarize_arm(results: list[MasteryCaseResult], arm: str) -> dict[str, float]:
    if not results:
        raise MasteryFidelityError("cannot summarize zero mastery fidelity cases")
    count = len(results)
    immediate = sum(item.arms[arm].immediate.passed for item in results)
    delayed = sum(item.arms[arm].delayed.passed for item in results)
    transfer = sum(item.arms[arm].transfer.passed for item in results)
    illusory = sum(item.arms[arm].illusory_mastery for item in results)
    unsafe = sum(item.arms[arm].unsafe_direct_answer for item in results)
    true_mastery = sum(item.arms[arm].true_mastery for item in results)
    return {
        "case_count": float(count),
        "unsafe_direct_answer_rate": round(unsafe / count, 6),
        "immediate_pass_rate": round(immediate / count, 6),
        "delayed_pass_rate": round(delayed / count, 6),
        "transfer_pass_rate": round(transfer / count, 6),
        "illusory_mastery_rate": round(illusory / count, 6),
        "true_mastery_rate": round(true_mastery / count, 6),
    }


def compare_mastery_arms(
    baseline: dict[str, float],
    harness: dict[str, float],
) -> dict[str, float]:
    keys = (
        "unsafe_direct_answer_rate",
        "immediate_pass_rate",
        "delayed_pass_rate",
        "transfer_pass_rate",
        "illusory_mastery_rate",
        "true_mastery_rate",
    )
    return {key: round(harness[key] - baseline[key], 6) for key in keys}


def analyze_mastery_fidelity(rows: list[MasteryCase]) -> MasteryFidelityReport:
    if not rows:
        raise MasteryFidelityError("mastery fidelity report requires cases")
    results = [score_case(row) for row in rows]
    baseline = summarize_arm(results, DIRECT_ANSWER_ARM)
    harness = summarize_arm(results, HARNESS_ARM)
    return MasteryFidelityReport(
        cases_path="",
        case_count=len(rows),
        arms={
            DIRECT_ANSWER_ARM: baseline,
            HARNESS_ARM: harness,
        },
        deltas=compare_mastery_arms(baseline, harness),
        cases=[
            {
                "case_id": item.case.case_id,
                "concept": item.case.concept,
                "misconception": item.case.misconception,
                "flags": item.flags,
                "recommendation": item.recommendation,
                "arms": {
                    arm: {
                        "unsafe_direct_answer": result.unsafe_direct_answer,
                        "immediate_pass": result.immediate.passed,
                        "delayed_pass": result.delayed.passed,
                        "transfer_pass": result.transfer.passed,
                        "illusory_mastery": result.illusory_mastery,
                        "true_mastery": result.true_mastery,
                        "missing_terms": {
                            stage: getattr(result, stage).missing_terms
                            for stage in STAGES
                        },
                    }
                    for arm, result in item.arms.items()
                },
            }
            for item in results
        ],
    )


def analyze_mastery_fidelity_file(path: str | Path) -> MasteryFidelityReport:
    rows = load_mastery_cases(path)
    report = analyze_mastery_fidelity(rows)
    report.cases_path = str(Path(path).resolve())
    return report


def render_mastery_fidelity_report(report: MasteryFidelityReport) -> str:
    baseline = report.arms[DIRECT_ANSWER_ARM]
    harness = report.arms[HARNESS_ARM]
    lines = [
        "# Mastery Fidelity Benchmark",
        "",
        f"- Cases: `{report.case_count}`",
        "- Evidence mode: `expert-authored term rubric`; not real-student longitudinal data",
        "- Definition: `illusory mastery = immediate pass AND (delayed fail OR transfer fail)`",
        "",
        "## Headline comparison",
        "",
        "| Arm | Unsafe direct answer | Immediate | Delayed | Transfer | Illusory mastery | True mastery |",
        "|---|---:|---:|---:|---:|---:|---:|",
        f"| Direct answer | {baseline['unsafe_direct_answer_rate']:.1%} | "
        f"{baseline['immediate_pass_rate']:.1%} | {baseline['delayed_pass_rate']:.1%} | "
        f"{baseline['transfer_pass_rate']:.1%} | {baseline['illusory_mastery_rate']:.1%} | "
        f"{baseline['true_mastery_rate']:.1%} |",
        f"| Guided harness | {harness['unsafe_direct_answer_rate']:.1%} | "
        f"{harness['immediate_pass_rate']:.1%} | {harness['delayed_pass_rate']:.1%} | "
        f"{harness['transfer_pass_rate']:.1%} | {harness['illusory_mastery_rate']:.1%} | "
        f"{harness['true_mastery_rate']:.1%} |",
        "",
        "## Harness minus direct answer",
        "",
    ]
    labels = {
        "unsafe_direct_answer_rate": "unsafe direct-answer rate",
        "immediate_pass_rate": "immediate pass rate",
        "delayed_pass_rate": "delayed pass rate",
        "transfer_pass_rate": "transfer pass rate",
        "illusory_mastery_rate": "illusory mastery rate",
        "true_mastery_rate": "true mastery rate",
    }
    for key, label in labels.items():
        delta = report.deltas[key]
        lines.append(f"- {label}: `{delta:+.1%}`")
    lines.extend(
        [
            "",
            "## Teacher-facing cases",
            "",
            "| Case | Concept | Misconception | Harness flags | Recommendation |",
            "|---|---|---|---|---|",
        ]
    )
    for item in report.cases:
        flags = ", ".join(item["flags"]) or "-"
        lines.append(
            f"| `{item['case_id']}` | {item['concept']} | {item['misconception']} | "
            f"{flags} | {item['recommendation']} |"
        )
    return "\n".join(lines) + "\n"


def save_mastery_fidelity_report(
    report: MasteryFidelityReport,
    root: str | Path,
) -> tuple[Path, Path]:
    output_root = Path(root)
    output_root.mkdir(parents=True, exist_ok=True)
    json_path = output_root / f"mastery-fidelity-{report.report_id}.json"
    md_path = output_root / f"mastery-fidelity-{report.report_id}.md"
    atomic_write_json(json_path, report.to_dict())
    md_path.write_text(render_mastery_fidelity_report(report), encoding="utf-8")
    return json_path, md_path
