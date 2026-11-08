"""Evaluation-driven, human-approved self-improvement helpers.

This module intentionally does **not** modify source code recursively.  It
turns auditable eval failures into small, reversible candidate patches, runs
them in isolation, and records a human approval gate before anything becomes
active.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .graph_eval import GraphEvalCase, GraphEvalReport, GraphEvalRunner
from .promotion import sha256_bytes, sha256_json
from .routing_experiment import clone_eval_workspace


PROPOSAL_DECISION = "candidate_for_promotion_after_human_review"
ALLOWED_PATCH_OPERATIONS = {"merge_focus_terms"}


def _sha256(value: str | bytes) -> str:
    return sha256_bytes(value)


def _parse_list_from_details(details: str, labels: tuple[str, ...]) -> list[str]:
    values: list[str] = []
    for label in labels:
        match = re.search(rf"{re.escape(label)}=\[([^]]*)\]", details)
        if not match:
            continue
        raw = "[" + match.group(1) + "]"
        try:
            parsed = ast.literal_eval(raw)
            values.extend(str(item) for item in parsed)
        except (ValueError, SyntaxError):
            continue
    unique: list[str] = []
    for item in values:
        if item not in unique:
            unique.append(item)
    return unique


def report_sha256(report: GraphEvalReport | dict[str, Any]) -> str:
    value = report.to_dict() if isinstance(report, GraphEvalReport) else report
    return sha256_json(value)


def propose_focus_term_patch(
    baseline: GraphEvalReport | dict[str, Any],
) -> CandidatePatch | None:
    """Turn missing required material terms into a narrow graph-input patch."""

    value = baseline.to_dict() if isinstance(baseline, GraphEvalReport) else baseline
    failed_terms: list[str] = []
    failure_names: list[str] = []
    for verification in value.get("verifications", []):
        if verification.get("passed") is not False:
            continue
        name = str(verification.get("name", ""))
        details = str(verification.get("details", ""))
        if name == "grounded_terms":
            missing = _parse_list_from_details(
                details,
                ("not_in_output", "not_in_material"),
            )
            failed_terms.extend(missing)
            failure_names.append(name)
        elif name == "required_terms":
            missing = _parse_list_from_details(details, ("missing",))
            failed_terms.extend(missing)
            failure_names.append(name)

    if not failed_terms:
        return None

    inputs = dict(value.get("inputs", {}))
    current_terms = [str(item) for item in inputs.get("focus_terms", [])]
    focus_terms = list(current_terms)
    for term in failed_terms:
        if term not in focus_terms:
            focus_terms.append(term)

    report_eval_id = str(value.get("eval_id", "unknown"))
    return CandidatePatch(
        proposal_id=uuid.uuid4().hex,
        created_at=time.time(),
        graph_id=str(value.get("graph_id", "")),
        case_id=str(value.get("case_id", "")),
        operation="merge_focus_terms",
        patch={"focus_terms": focus_terms},
        rationale=(
            "Add terms that the education verifier found missing from output; "
            "terms remain material-grounded and are validated before promotion."
        ),
        source_eval_id=report_eval_id,
        source_report_sha256=report_sha256(value),
        failure_names=list(dict.fromkeys(failure_names)),
    )


def propose_patches(
    reports: Iterable[GraphEvalReport | dict[str, Any]],
) -> list[CandidatePatch]:
    proposals: list[CandidatePatch] = []
    seen: set[tuple[str, str]] = set()
    for report in reports:
        proposal = propose_focus_term_patch(report)
        if proposal is None:
            continue
        key = (proposal.case_id, tuple(proposal.patch.get("focus_terms", [])))
        if key in seen:
            continue
        seen.add(key)
        proposals.append(proposal)
    return proposals


@dataclass
class CandidatePatch:
    proposal_id: str
    created_at: float
    graph_id: str
    case_id: str
    operation: str
    patch: dict[str, Any]
    rationale: str
    source_eval_id: str
    source_report_sha256: str
    failure_names: list[str]
    status: str = "proposed"
    decision: str | None = None
    candidate_report_path: str | None = None
    candidate_report_sha256: str | None = None
    baseline_metrics: dict[str, Any] = field(default_factory=dict)
    candidate_metrics: dict[str, Any] = field(default_factory=dict)
    comparison: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RSIApproval:
    proposal_id: str
    action: str
    decision: str
    approver: str
    reason: str
    candidate_report_path: str
    candidate_report_sha256: str
    patch_sha256: str
    approved_at: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class RSIProposalError(ValueError):
    pass


class RSIProposalStore:
    """Append-only proposal and approval history."""

    def __init__(self, root: str | Path = Path(".evo/rsi")):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    @property
    def proposals_path(self) -> Path:
        return self.root / "proposals.jsonl"

    @property
    def approvals_path(self) -> Path:
        return self.root / "approvals.jsonl"

    @property
    def active_patches_path(self) -> Path:
        return self.root / "active_patches.json"

    def append_proposals(self, proposals: Iterable[CandidatePatch]) -> list[CandidatePatch]:
        values = list(proposals)
        with self.proposals_path.open("a", encoding="utf-8") as handle:
            for proposal in values:
                handle.write(
                    json.dumps(proposal.to_dict(), ensure_ascii=False, default=str)
                    + "\n"
                )
        return values

    def proposals(self) -> list[dict[str, Any]]:
        if not self.proposals_path.exists():
            return []
        return [
            json.loads(line)
            for line in self.proposals_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def latest_proposal(self, proposal_id: str) -> dict[str, Any] | None:
        matches = [
            item for item in self.proposals() if item.get("proposal_id") == proposal_id
        ]
        return matches[-1] if matches else None

    def append_evaluation(
        self,
        proposal: CandidatePatch,
        *,
        candidate_report_path: Path,
        decision: str,
    ) -> CandidatePatch:
        proposal.status = decision
        proposal.decision = decision
        proposal.candidate_report_path = str(candidate_report_path.resolve())
        proposal.candidate_report_sha256 = sha256_bytes(
            candidate_report_path.read_bytes()
        )
        with self.proposals_path.open("a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(proposal.to_dict(), ensure_ascii=False, default=str) + "\n"
            )
        return proposal

    def approve(
        self,
        proposal_id: str,
        *,
        approver: str,
        reason: str,
        confirm: bool = False,
    ) -> tuple[dict[str, Any], RSIApproval]:
        if not confirm:
            raise RSIProposalError("approval requires explicit confirm=true")
        latest = self.latest_proposal(proposal_id)
        if latest is None:
            raise RSIProposalError(f"proposal not found: {proposal_id}")
        if latest.get("status") != PROPOSAL_DECISION:
            raise RSIProposalError(
                f"proposal status is not promotionable: {latest.get('status')!r}"
            )
        if not approver.strip():
            raise RSIProposalError("approval requires a named approver")
        if not reason.strip():
            raise RSIProposalError("approval requires a review reason")

        report_path = Path(str(latest.get("candidate_report_path", "")))
        if not report_path.exists():
            raise RSIProposalError(f"candidate report missing: {report_path}")
        report_sha = sha256_bytes(report_path.read_bytes())
        if latest.get("candidate_report_sha256") != report_sha:
            raise RSIProposalError("candidate report hash mismatch")
        patch_sha = sha256_json(latest.get("patch", {}))
        approval = RSIApproval(
            proposal_id=proposal_id,
            action="approve",
            decision=PROPOSAL_DECISION,
            approver=approver.strip(),
            reason=reason.strip(),
            candidate_report_path=str(report_path.resolve()),
            candidate_report_sha256=report_sha,
            patch_sha256=patch_sha,
            approved_at=time.time(),
        )
        with self.approvals_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(approval.to_dict(), ensure_ascii=False) + "\n")
        self._write_active_patch(latest, approval)
        return latest, approval

    def _atomic_write(self, path: Path, value: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        temp_path.write_text(
            json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )
        os.replace(temp_path, path)

    def _active_key(self, proposal: dict[str, Any]) -> str:
        return f"{proposal.get('graph_id')}::{proposal.get('case_id')}"

    def _write_active_patch(
        self,
        proposal: dict[str, Any],
        approval: RSIApproval,
    ) -> dict[str, Any]:
        active_patches: dict[str, Any] = {}
        if self.active_patches_path.exists():
            active_patches = json.loads(
                self.active_patches_path.read_text(encoding="utf-8")
            )
        active = {
            "proposal_id": proposal["proposal_id"],
            "graph_id": proposal["graph_id"],
            "case_id": proposal["case_id"],
            "operation": proposal["operation"],
            "patch": proposal["patch"],
            "candidate_report_path": proposal["candidate_report_path"],
            "candidate_report_sha256": proposal["candidate_report_sha256"],
            "patch_sha256": approval.patch_sha256,
            "approver": approval.approver,
            "approved_at": approval.approved_at,
        }
        active_patches[self._active_key(proposal)] = active
        self._atomic_write(self.active_patches_path, active_patches)
        return active

    def active_patch(
        self,
        *,
        graph_id: str,
        case_id: str,
    ) -> dict[str, Any] | None:
        if not self.active_patches_path.exists():
            return None
        values = json.loads(self.active_patches_path.read_text(encoding="utf-8"))
        return values.get(f"{graph_id}::{case_id}")

    def apply_active_patch(self, case: GraphEvalCase) -> GraphEvalCase:
        active = self.active_patch(graph_id=case.graph_id, case_id=case.case_id)
        if active is None:
            return case
        proposal_id = str(active.get("proposal_id"))
        latest = self.latest_proposal(proposal_id)
        if latest is None:
            raise RSIProposalError(f"active proposal not found: {proposal_id}")
        return apply_candidate_patch(case, latest)

    def approvals(self) -> list[dict[str, Any]]:
        if not self.approvals_path.exists():
            return []
        return [
            json.loads(line)
            for line in self.approvals_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]


def apply_candidate_patch(
    case: GraphEvalCase,
    proposal: CandidatePatch | dict[str, Any],
) -> GraphEvalCase:
    value = proposal.to_dict() if isinstance(proposal, CandidatePatch) else proposal
    if value.get("operation") != "merge_focus_terms":
        raise RSIProposalError(
            f"unsupported rsi patch operation: {value.get('operation')!r}"
        )
    patch = value.get("patch", {})
    unknown = set(patch) - {"focus_terms"}
    if unknown:
        raise RSIProposalError(
            f"unsupported focus-term patch keys: {', '.join(sorted(unknown))}"
        )
    if not isinstance(patch.get("focus_terms"), list):
        raise RSIProposalError("focus_terms patch must be a list")
    if value.get("case_id") != case.case_id or value.get("graph_id") != case.graph_id:
        raise RSIProposalError("candidate patch targets a different graph/case")

    current = [str(item) for item in case.inputs.get("focus_terms", [])]
    merged = list(current)
    for term in patch["focus_terms"]:
        term = str(term)
        if term not in merged:
            merged.append(term)
    return GraphEvalCase(
        **{
            **asdict(case),
            "inputs": {**case.inputs, "focus_terms": merged},
            "source_path": case.source_path,
        }
    )


def _metrics(report: GraphEvalReport) -> dict[str, Any]:
    return {
        "passed": report.passed,
        "passed_checks": report.passed_checks,
        "total_checks": report.total_checks,
        "total_tokens": int(report.total_usage.get("total_tokens", 0)),
        "duration_seconds": report.duration_seconds,
    }


def _compare(
    baseline: dict[str, Any],
    candidate: dict[str, Any],
) -> tuple[str | None, str]:
    if candidate["passed"] and not baseline["passed"]:
        return "candidate", "candidate_passes_and_baseline_fails"
    if not candidate["passed"] and baseline["passed"]:
        return None, "candidate_regresses_case_pass"
    if candidate["passed_checks"] > baseline["passed_checks"]:
        return "candidate", "more_passing_checks"
    if candidate["passed_checks"] < baseline["passed_checks"]:
        return None, "fewer_passing_checks"
    if candidate["total_tokens"] < baseline["total_tokens"]:
        return "candidate", "equal_quality_fewer_total_tokens"
    if candidate["total_tokens"] > baseline["total_tokens"]:
        return None, "more_total_tokens"
    if candidate["duration_seconds"] < baseline["duration_seconds"]:
        return "candidate", "equal_metrics_faster"
    return None, "tie_no_promotion"


@dataclass
class RSIComparison:
    proposal: CandidatePatch
    baseline: dict[str, Any]
    candidate: dict[str, Any]
    winner: str | None
    basis: str
    decision: str
    candidate_report_path: str


@dataclass
class RSIExperimentReport:
    experiment_id: str
    proposal_count: int
    comparisons: list[RSIComparison]
    created_at: float
    experiment_root: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "experiment_id": self.experiment_id,
            "proposal_count": self.proposal_count,
            "comparisons": [
                {
                    "proposal": item.proposal.to_dict(),
                    "baseline": item.baseline,
                    "candidate": item.candidate,
                    "winner": item.winner,
                    "basis": item.basis,
                    "decision": item.decision,
                    "candidate_report_path": item.candidate_report_path,
                }
                for item in self.comparisons
            ],
            "created_at": self.created_at,
            "experiment_root": self.experiment_root,
        }


class RSIRunner:
    """Generate safe input patches, evaluate them, and record decisions."""

    def __init__(
        self,
        *,
        baseline_reports: Iterable[GraphEvalReport | dict[str, Any]],
        eval_cases: Iterable[GraphEvalCase],
        graph_eval_runner: GraphEvalRunner,
        source_workspace: Path,
        experiment_root: Path,
        proposal_store: RSIProposalStore | None = None,
    ):
        self.baseline_reports = list(baseline_reports)
        self.eval_cases = list(eval_cases)
        self.graph_eval_runner = graph_eval_runner
        self.source_workspace = Path(source_workspace)
        self.experiment_root = Path(experiment_root)
        self.proposal_store = proposal_store or RSIProposalStore(
            experiment_root / "proposals"
        )

    async def run(self) -> RSIExperimentReport:
        experiment_id = uuid.uuid4().hex
        root = self.experiment_root / experiment_id
        cases_by_id = {case.case_id: case for case in self.eval_cases}
        baselines_by_id: dict[str, GraphEvalReport | dict[str, Any]] = {}
        for report in self.baseline_reports:
            value = report.to_dict() if isinstance(report, GraphEvalReport) else report
            baselines_by_id[str(value.get("case_id"))] = report

        proposals = propose_patches(self.baseline_reports)
        self.proposal_store.append_proposals(proposals)
        comparisons: list[RSIComparison] = []

        for proposal in proposals:
            case = cases_by_id.get(proposal.case_id)
            baseline = baselines_by_id.get(proposal.case_id)
            if case is None or baseline is None:
                proposal.status = "skipped_missing_case"
                continue

            candidate_case = apply_candidate_patch(case, proposal)
            workspace = clone_eval_workspace(
                self.source_workspace,
                root / "workspaces" / proposal.proposal_id,
            )
            candidate_report_path = (
                root / "reports" / f"{proposal.proposal_id}.json"
            )
            candidate_report_path.parent.mkdir(parents=True, exist_ok=True)
            self.graph_eval_runner.reports_dir = candidate_report_path.parent
            candidate = await self.graph_eval_runner.run_case(
                candidate_case,
                workspace,
            )
            candidate_report_path.write_text(
                json.dumps(candidate.to_dict(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

            baseline_value = (
                baseline.to_dict() if isinstance(baseline, GraphEvalReport) else baseline
            )
            baseline_metrics = _metrics(
                GraphEvalReport(**baseline_value)
            )
            candidate_metrics = _metrics(candidate)
            winner, basis = _compare(baseline_metrics, candidate_metrics)
            if winner == "candidate" and candidate.passed:
                decision = PROPOSAL_DECISION
            else:
                decision = f"rejected_{basis}"
            proposal.status = decision
            proposal.decision = decision
            proposal.candidate_report_path = str(candidate_report_path.resolve())
            proposal.candidate_report_sha256 = _sha256(
                candidate_report_path.read_bytes()
            )
            proposal.baseline_metrics = baseline_metrics
            proposal.candidate_metrics = candidate_metrics
            proposal.comparison = {"winner": winner, "basis": basis}

            comparisons.append(
                RSIComparison(
                    proposal=proposal,
                    baseline=baseline_metrics,
                    candidate=candidate_metrics,
                    winner=winner,
                    basis=basis,
                    decision=decision,
                    candidate_report_path=str(candidate_report_path.resolve()),
                )
            )
            self.proposal_store.append_proposals([proposal])

        return RSIExperimentReport(
            experiment_id=experiment_id,
            proposal_count=len(proposals),
            comparisons=comparisons,
            created_at=time.time(),
            experiment_root=str(root),
        )


def render_rsi_report(report: RSIExperimentReport) -> str:
    lines = [
        "# RSI Candidate Report",
        "",
        f"- Experiment: `{report.experiment_id}`",
        f"- Proposals: `{report.proposal_count}`",
        f"- Root: `{report.experiment_root}`",
        "",
        "| Proposal | Case | Winner | Basis | Decision |",
        "|---|---|---|---|---|",
    ]
    for item in report.comparisons:
        lines.append(
            f"| `{item.proposal.proposal_id}` | `{item.proposal.case_id}` | "
            f"{item.winner or '`<none>`'} | `{item.basis}` | `{item.decision}` |"
        )
    lines.extend(
        [
            "",
            "All candidates remain inactive until `rsi approve --confirm` succeeds.",
        ]
    )
    return "\n".join(lines) + "\n"


def save_rsi_report(
    report: RSIExperimentReport,
    root: Path,
) -> tuple[Path, Path]:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    json_path = root / f"{report.experiment_id}.json"
    md_path = root / f"{report.experiment_id}.md"
    json_path.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    md_path.write_text(render_rsi_report(report), encoding="utf-8")
    return json_path, md_path
