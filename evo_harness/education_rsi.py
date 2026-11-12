"""Replay-based policy self-improvement for the education control plane.

This module does not rewrite prompts or source code.  It treats pedagogical
thresholds as a small, auditable policy surface: online monitor failures propose
candidate thresholds, replayed episodes probe the candidate, and only a
non-regressive candidate can enter human approval.
"""

from __future__ import annotations

import hashlib
import json
import ast
import re
import statistics
import time
import uuid
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .education import (
    EducationPolicy,
    atomic_write_json,
)
from .education_eval import (
    EducationEpisodeRunner,
    EpisodeResult,
    EpisodeSpec,
)
from .graph_eval import GraphEvalRunner
from .promotion import sha256_bytes
from .stability import load_graph_eval_reports_for_stability, summarize_stability


CANDIDATE_DECISION = "candidate_for_human_review"
REJECTED_DECISION = "rejected_replay_regression"
TIE_DECISION = "tie_no_promotion"
EDITABLE_POLICY_FIELDS = {
    "retrieval_top_k",
    "min_evidence_count",
    "min_evidence_score",
    "low_mastery",
    "max_hint_depth",
}
POLICY_PATCH_BOUNDS = {
    "retrieval_top_k": (1, 10),
    "min_evidence_count": (1, 5),
    "min_evidence_score": (1.0, 2.0),
    "low_mastery": (0.10, 0.70),
    "max_hint_depth": (1, 4),
}
RETRIEVAL_APPLICABLE_GRAPHS = {"edu.rag-explain.graph"}
GRAPH_STABILITY_HIGHER_IS_BETTER_METRICS = (
    "single_pass_rate",
    "pass_at_k",
    "pass_hat_k",
    "all_pass_rate",
    "any_pass_rate",
    "consistency_rate",
)
GRAPH_STABILITY_LOWER_IS_BETTER_METRICS = (
    "unstable_case_count",
    "mean_tool_errors",
)


def policy_hash(policy: EducationPolicy) -> str:
    value = policy.to_dict()
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def candidate_id_for_policy(
    current_policy: EducationPolicy,
    candidate_policy: EducationPolicy,
) -> str:
    """Stable identity so archive rows can be compared across replays."""

    payload = {
        "current": policy_hash(current_policy),
        "candidate": policy_hash(candidate_policy),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()[:16]


def validate_policy_patch(
    current_policy: EducationPolicy,
    patch: dict[str, Any],
    *,
    context: str = "candidate",
) -> None:
    """Reject reward-hacking or source-editing policy patches before replay."""

    errors: list[str] = []
    for key in patch:
        if key not in EDITABLE_POLICY_FIELDS:
            errors.append(f"{key}: field is outside the editable policy surface")
            continue
        low, high = POLICY_PATCH_BOUNDS[key]
        try:
            value = float(patch[key])
        except (TypeError, ValueError):
            errors.append(f"{key}: value is not numeric")
            continue
        if not low <= value <= high:
            errors.append(f"{key}: {value} outside safe bounds [{low}, {high}]")
    unchanged = [
        key for key in patch
        if patch.get(key) == getattr(current_policy, key, object())
    ]
    if unchanged:
        errors.append("no-op changes: " + ", ".join(sorted(unchanged)))
    if errors:
        raise EducationRSIError(f"unsafe {context} patch: " + "; ".join(errors))


def derive_education_policy_candidate(
    scores: Iterable[dict[str, Any]],
    *,
    current_policy: EducationPolicy,
    source_label: str = "online-monitor",
) -> "EducationPolicyCandidate | None":
    """Derive one bounded policy candidate from recurring online flags."""

    rows = [row for row in scores if isinstance(row, dict)]
    if not rows:
        return None

    flags: Counter[str] = Counter()
    score_ids: list[str] = []
    for row in rows:
        score_ids.append(str(row.get("score_id", "")))
        for flag in row.get("flags", []):
            flags[str(flag)] += 1

    patch: dict[str, Any] = {}
    reasons: list[str] = []

    weak_evidence = flags.get("weak_evidence", 0)
    weak_grounding = flags.get("weak_grounding", 0)
    if weak_evidence:
        next_top_k = min(10, current_policy.retrieval_top_k + 2)
        next_count = min(5, current_policy.min_evidence_count + 1)
        if next_top_k != current_policy.retrieval_top_k:
            patch["retrieval_top_k"] = next_top_k
        if next_count != current_policy.min_evidence_count:
            patch["min_evidence_count"] = next_count
        if current_policy.min_evidence_score > 1.0:
            # Return to the standard gate before loosening pedagogy further.
            patch["min_evidence_score"] = 1.0
        reasons.append(
            f"weak evidence observed {weak_evidence} time(s); "
            "increase retrieval budget and normalize evidence score gate"
        )
    elif weak_grounding:
        next_top_k = min(10, current_policy.retrieval_top_k + 2)
        if next_top_k != current_policy.retrieval_top_k:
            patch["retrieval_top_k"] = next_top_k
        reasons.append(
            f"weak output grounding observed {weak_grounding} time(s); "
            "increase retrieval budget before changing prompts"
        )

    confusion = flags.get("learner_confusion", 0)
    if confusion:
        next_low_mastery = min(
            0.70,
            round(current_policy.low_mastery + 0.10, 6),
        )
        next_hint_depth = min(4, current_policy.max_hint_depth + 1)
        if next_low_mastery != current_policy.low_mastery:
            patch["low_mastery"] = next_low_mastery
        if next_hint_depth != current_policy.max_hint_depth:
            patch["max_hint_depth"] = next_hint_depth
        reasons.append(
            f"learner confusion observed {confusion} time(s); "
            "prefer scaffolds and hints over full explanation"
        )

    if not patch:
        return None

    candidate_policy = EducationPolicy.from_dict(
        {
            **current_policy.to_dict(),
            **patch,
        }
    )
    validate_policy_patch(current_policy, patch)
    candidate_id = candidate_id_for_policy(current_policy, candidate_policy)
    changes = {
        key: {
            "old": getattr(current_policy, key),
            "new": getattr(candidate_policy, key),
        }
        for key in patch
    }
    return EducationPolicyCandidate(
        candidate_id=candidate_id,
        created_at=time.time(),
        source_label=source_label,
        source_score_ids=score_ids,
        source_flags=dict(flags),
        current_policy=current_policy.to_dict(),
        candidate_policy=candidate_policy.to_dict(),
        patch=patch,
        changes=changes,
        rationale="; ".join(reasons),
    )


def _missing_required_terms(report: dict[str, Any]) -> list[str]:
    terms: list[str] = []
    for verification in report.get("verifications", []):
        if not isinstance(verification, dict):
            continue
        if verification.get("name") != "required_terms" or verification.get("passed"):
            continue
        details = str(verification.get("details", ""))
        match = re.search(r"missing\s*=\s*(\[.*?\])", details)
        if not match:
            continue
        try:
            value = ast.literal_eval(match.group(1))
        except (ValueError, SyntaxError):
            continue
        terms.extend(str(item) for item in value if str(item))
    return list(dict.fromkeys(terms))


def derive_stability_policy_candidate(
    stability_report: "dict[str, Any] | object",
    *,
    current_policy: EducationPolicy,
    failed_eval_reports: Iterable[dict[str, Any]] | None = None,
    source_label: str = "graph-eval-stability",
) -> "EducationPolicyCandidate | None":
    """Turn a repeated-run pass^k failure into one bounded policy candidate.

    The evidence is not a single failed run.  A candidate is proposed only when
    the stability report marks a case unstable (i.e. it is neither all-pass nor
    all-fail).  Missing required terms are attribution evidence; the patch only
    expands bounded retrieval context on graphs whose execution actually uses
    retrieval, and never edits a verifier or prompt.
    """

    raw_report = (
        stability_report.to_dict()
        if hasattr(stability_report, "to_dict")
        else stability_report
    )
    if not isinstance(raw_report, dict):
        raise EducationRSIError("stability report must be a dict or dataclass")

    unstable_cases = [
        item
        for item in raw_report.get("cases", [])
        if isinstance(item, dict) and item.get("unstable")
    ]
    if not unstable_cases:
        return None

    unstable_graph_ids = {
        str(item.get("graph_id", "")) for item in unstable_cases
    }
    if not unstable_graph_ids or not unstable_graph_ids.issubset(
        RETRIEVAL_APPLICABLE_GRAPHS
    ):
        # Do not pretend that retrieval_top_k can fix a full-file read graph.
        # A policy patch without an execution pathway is not a valid candidate.
        return None

    if failed_eval_reports is None:
        source_dir = raw_report.get("source_dir")
        try:
            all_eval_reports = load_graph_eval_reports_for_stability(source_dir or "")
        except (OSError, TypeError, ValueError):
            all_eval_reports = []
        failed_eval_reports = [row for row in all_eval_reports if not row.get("passed")]

    failed_by_case: dict[str, list[dict[str, Any]]] = {}
    for report in failed_eval_reports:
        if not isinstance(report, dict):
            continue
        failed_by_case.setdefault(str(report.get("case_id", "")), []).append(report)

    missing_terms: list[str] = []
    failed_run_ids: list[str] = []
    for case in unstable_cases:
        case_id = str(case.get("case_id", ""))
        failed_run_ids.extend(str(row.get("run_id", "")) for row in failed_by_case.get(case_id, []) if not row.get("passed"))
        for report in failed_by_case.get(case_id, []):
            if not report.get("passed"):
                missing_terms.extend(_missing_required_terms(report))
    missing_terms = list(dict.fromkeys(missing_terms))
    failed_run_ids = list(dict.fromkeys(failed_run_ids))

    next_top_k = min(10, current_policy.retrieval_top_k + 2)
    if next_top_k == current_policy.retrieval_top_k:
        return None
    patch = {"retrieval_top_k": next_top_k}
    validate_policy_patch(current_policy, patch)

    candidate_policy = EducationPolicy.from_dict(
        {**current_policy.to_dict(), **patch}
    )
    flags = {
        "unstable_case_count": int(raw_report.get("unstable_case_count", len(unstable_cases))),
        "missing_required_term_count": len(missing_terms),
    }
    reasons = [
        f"{len(unstable_cases)} unstable case(s) in pass^k stability set",
    ]
    if missing_terms:
        reasons.append("repeated missing required terms: " + ", ".join(missing_terms))
    reasons.append("increase bounded retrieval context; verifier and prompt remain immutable")
    return EducationPolicyCandidate(
        candidate_id=candidate_id_for_policy(current_policy, candidate_policy),
        created_at=time.time(),
        source_label=source_label,
        source_score_ids=failed_run_ids,
        source_flags=flags,
        current_policy=current_policy.to_dict(),
        candidate_policy=candidate_policy.to_dict(),
        patch=patch,
        changes={
            "retrieval_top_k": {
                "old": current_policy.retrieval_top_k,
                "new": next_top_k,
            }
        },
        rationale="; ".join(reasons),
    )


def compare_graph_stability_replay(
    baseline: dict[str, Any],
    candidate: dict[str, Any],
) -> tuple[list[str], list[str], str]:
    """Compare same-surface stability summaries before human approval."""

    improvements: list[str] = []
    regressions: list[str] = []
    tolerance = 1e-9
    for metric in GRAPH_STABILITY_HIGHER_IS_BETTER_METRICS:
        base = float(baseline.get(metric, 0.0))
        cand = float(candidate.get(metric, 0.0))
        if cand > base + tolerance:
            improvements.append(metric)
        elif cand < base - tolerance:
            regressions.append(metric)
    for metric in GRAPH_STABILITY_LOWER_IS_BETTER_METRICS:
        base = float(baseline.get(metric, 0.0))
        cand = float(candidate.get(metric, 0.0))
        if cand < base - tolerance:
            improvements.append(metric)
        elif cand > base + tolerance:
            regressions.append(metric)
    if regressions:
        return improvements, regressions, REJECTED_DECISION
    if improvements:
        return improvements, regressions, CANDIDATE_DECISION
    return improvements, regressions, TIE_DECISION


class EducationGraphStabilityReplay:
    """Replay a candidate on the same graph cases that produced pass^k."""

    def __init__(
        self,
        *,
        candidate: EducationPolicyCandidate,
        graph_id: str,
        evals_dir: Path,
        workspace: Path,
        reports_root: Path,
        graph_runner_builder: Any,
        graph_provider: Any,
        repeats: int,
        store: EducationPolicyCandidateStore,
        graph_eval_runner_factory: Any = None,
    ):
        self.candidate = candidate
        self.graph_id = graph_id
        self.evals_dir = Path(evals_dir)
        self.workspace = Path(workspace)
        self.reports_root = Path(reports_root)
        self.graph_runner_builder = graph_runner_builder
        self.graph_provider = graph_provider
        self.repeats = repeats
        self.store = store
        self.graph_eval_runner_factory = graph_eval_runner_factory
        if self.repeats < 2:
            raise EducationRSIError("stability replay requires repeats >= 2")
        if self.graph_id not in RETRIEVAL_APPLICABLE_GRAPHS:
            raise EducationRSIError(
                f"policy candidate has no execution pathway on graph: {graph_id}"
            )

    def _runner(self, label: str) -> Any:
        reports_dir = self.reports_root / label
        if self.graph_eval_runner_factory is not None:
            return self.graph_eval_runner_factory(reports_dir)
        return GraphEvalRunner(
            graph_runner_builder=self.graph_runner_builder,
            graph_provider=self.graph_provider,
            evals_dir=self.evals_dir,
            reports_dir=reports_dir,
        )

    async def _arm(self, label: str, policy: EducationPolicy) -> dict[str, Any]:
        # The graph input contract exposes exactly one bounded policy effect:
        # retrieval budget. It never exposes prompt or verifier fields.
        reports = await self._runner(label).run_graph(
            self.graph_id,
            self.workspace,
            inputs_override={"retrieval_top_k": policy.retrieval_top_k},
            repeats=self.repeats,
        )
        rows = [
            report.to_dict() if hasattr(report, "to_dict") else dict(report)
            for report in reports
        ]
        summary = summarize_stability(
            rows,
            requested_k=self.repeats,
            source_dir=str((self.reports_root / label).resolve()),
        )
        return summary.to_dict()

    async def run(self) -> EducationPolicyCandidate:
        baseline_stability = await self._arm(
            "baseline",
            EducationPolicy.from_dict(self.candidate.current_policy),
        )
        candidate_stability = await self._arm(
            "candidate",
            candidate_policy_from(self.candidate),
        )
        improvements, regressions, decision = compare_graph_stability_replay(
            baseline_stability,
            candidate_stability,
        )
        candidate = self.candidate
        candidate.status = decision
        candidate.decision = decision
        candidate.baseline_metrics = {
            key: float(baseline_stability.get(key, 0.0))
            for key in (
                "single_pass_rate",
                "pass_at_k",
                "pass_hat_k",
                "all_pass_rate",
                "any_pass_rate",
                "consistency_rate",
                "unstable_case_count",
                "mean_duration",
                "duration_stdev",
                "mean_tokens",
                "token_stdev",
                "mean_tool_errors",
            )
        }
        candidate.candidate_metrics = {
            key: float(candidate_stability.get(key, 0.0))
            for key in candidate.baseline_metrics
        }
        candidate.improvements = improvements
        candidate.regressions = regressions

        report_path = self.reports_root / "replay_report.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(
                {
                    "candidate": candidate.to_dict(),
                    "graph_id": self.graph_id,
                    "evals_dir": str(self.evals_dir.resolve()),
                    "repeats": self.repeats,
                    "baseline_stability": baseline_stability,
                    "candidate_stability": candidate_stability,
                },
                ensure_ascii=False,
                indent=2,
                default=str,
            ) + "\n",
            encoding="utf-8",
        )
        candidate = self.store.record_replay(
            candidate,
            replay_report_path=report_path,
        )
        self.store.archive(candidate)
        return candidate


@dataclass
class EducationPolicyCandidate:
    candidate_id: str
    created_at: float
    source_label: str
    source_score_ids: list[str]
    source_flags: dict[str, int]
    current_policy: dict[str, Any]
    candidate_policy: dict[str, Any]
    patch: dict[str, Any]
    changes: dict[str, Any]
    rationale: str
    status: str = "proposed"
    decision: str | None = None
    replay_report_path: str | None = None
    replay_report_sha256: str | None = None
    baseline_metrics: dict[str, float] = field(default_factory=dict)
    candidate_metrics: dict[str, float] = field(default_factory=dict)
    improvements: list[str] = field(default_factory=list)
    regressions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class EducationRSIApproval:
    candidate_id: str
    action: str
    approver: str
    reason: str
    replay_report_path: str
    replay_report_sha256: str
    candidate_policy_sha256: str
    approved_at: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class EducationRSIError(ValueError):
    pass


class EducationPolicyCandidateStore:
    """Append-only candidate, approval and active-policy storage."""

    def __init__(self, root: str | Path = Path(".evo/education_rsi")):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    @property
    def proposals_path(self) -> Path:
        return self.root / "candidates.jsonl"

    @property
    def approvals_path(self) -> Path:
        return self.root / "approvals.jsonl"

    @property
    def active_policy_path(self) -> Path:
        return self.root / "active_policy.json"

    @property
    def archive_dir(self) -> Path:
        return self.root / "archive"

    @property
    def archive_scores_path(self) -> Path:
        return self.archive_dir / "scores.jsonl"

    def propose(self, candidate: EducationPolicyCandidate) -> EducationPolicyCandidate:
        with self.proposals_path.open("a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(candidate.to_dict(), ensure_ascii=False, default=str) + "\n"
            )
        return candidate

    def candidates(self) -> list[dict[str, Any]]:
        if not self.proposals_path.exists():
            return []
        return [
            json.loads(line)
            for line in self.proposals_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def latest_candidate(self, candidate_id: str) -> dict[str, Any] | None:
        matches = [
            row
            for row in self.candidates()
            if row.get("candidate_id") == candidate_id
        ]
        return matches[-1] if matches else None

    def record_replay(
        self,
        candidate: EducationPolicyCandidate,
        *,
        replay_report_path: Path,
    ) -> EducationPolicyCandidate:
        candidate.replay_report_path = str(replay_report_path.resolve())
        candidate.replay_report_sha256 = sha256_bytes(
            Path(candidate.replay_report_path).read_bytes()
        )
        with self.proposals_path.open("a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(candidate.to_dict(), ensure_ascii=False, default=str) + "\n"
            )
        return candidate

    def approvals(self) -> list[dict[str, Any]]:
        if not self.approvals_path.exists():
            return []
        return [
            json.loads(line)
            for line in self.approvals_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def approve(
        self,
        candidate_id: str,
        *,
        approver: str,
        reason: str,
        confirm: bool = False,
    ) -> tuple[dict[str, Any], EducationRSIApproval]:
        latest = self.latest_candidate(candidate_id)
        if latest is None:
            raise EducationRSIError(f"candidate not found: {candidate_id}")
        if latest.get("status") != CANDIDATE_DECISION:
            raise EducationRSIError(
                f"candidate is not ready for approval: {latest.get('status')!r}"
            )
        if not confirm:
            raise EducationRSIError("approval requires explicit confirm=true")
        if not approver.strip():
            raise EducationRSIError("approval requires a named approver")
        if not reason.strip():
            raise EducationRSIError("approval requires a review reason")

        replay_path = Path(str(latest.get("replay_report_path", "")))
        if not replay_path.exists():
            raise EducationRSIError(f"replay report missing: {replay_path}")
        replay_sha = sha256_bytes(replay_path.read_bytes())
        if latest.get("replay_report_sha256") != replay_sha:
            raise EducationRSIError("replay report hash mismatch")

        policy = EducationPolicy.from_dict(latest["candidate_policy"])
        approval = EducationRSIApproval(
            candidate_id=candidate_id,
            action="approve",
            approver=approver.strip(),
            reason=reason.strip(),
            replay_report_path=str(replay_path.resolve()),
            replay_report_sha256=replay_sha,
            candidate_policy_sha256=policy_hash(policy),
            approved_at=time.time(),
        )
        with self.approvals_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(approval.to_dict(), ensure_ascii=False) + "\n")

        active = {
            "candidate_id": candidate_id,
            "policy": policy.to_dict(),
            "policy_sha256": approval.candidate_policy_sha256,
            "replay_report_path": approval.replay_report_path,
            "replay_report_sha256": approval.replay_report_sha256,
            "approver": approval.approver,
            "approved_at": approval.approved_at,
            "reason": approval.reason,
        }
        atomic_write_json(self.active_policy_path, active)
        return latest, approval

    def active_policy(self) -> EducationPolicy | None:
        if not self.active_policy_path.exists():
            return None
        raw = json.loads(self.active_policy_path.read_text(encoding="utf-8"))
        policy = EducationPolicy.from_dict(raw.get("policy", {}))
        current_hash = policy_hash(policy)
        if raw.get("policy_sha256") != current_hash:
            raise EducationRSIError("active education policy hash mismatch")
        replay_path = Path(str(raw.get("replay_report_path", "")))
        if replay_path.exists():
            replay_sha = sha256_bytes(replay_path.read_bytes())
            if raw.get("replay_report_sha256") != replay_sha:
                raise EducationRSIError("active education replay hash mismatch")
        else:
            raise EducationRSIError("active education replay report is missing")
        return policy

    def archive(
        self,
        candidate: EducationPolicyCandidate,
    ) -> Path:
        """Preserve an evaluated policy as part of the evolution archive."""

        if candidate.status not in {
            CANDIDATE_DECISION,
            REJECTED_DECISION,
            TIE_DECISION,
        }:
            raise EducationRSIError(
                "only replayed candidates can enter the archive"
            )
        snapshot = {
            "candidate_id": candidate.candidate_id,
            "created_at": candidate.created_at,
            "status": candidate.status,
            "decision": candidate.decision,
            "current_policy": candidate.current_policy,
            "candidate_policy": candidate.candidate_policy,
            "patch": candidate.patch,
            "baseline_metrics": candidate.baseline_metrics,
            "candidate_metrics": candidate.candidate_metrics,
            "improvements": candidate.improvements,
            "regressions": candidate.regressions,
            "replay_report_path": candidate.replay_report_path,
            "replay_report_sha256": candidate.replay_report_sha256,
            "archived_at": time.time(),
        }
        candidate_policy = candidate_policy_from(candidate)
        snapshot["policy_sha256"] = policy_hash(candidate_policy)
        path = self.archive_dir / f"{candidate.candidate_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(path, snapshot)
        score_row = {
            "candidate_id": candidate.candidate_id,
            "policy_sha256": snapshot["policy_sha256"],
            "status": candidate.status,
            "baseline_metrics": candidate.baseline_metrics,
            "candidate_metrics": candidate.candidate_metrics,
            "improvements": candidate.improvements,
            "regressions": candidate.regressions,
            "archived_at": snapshot["archived_at"],
        }
        with self.archive_scores_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(score_row, ensure_ascii=False, default=str) + "\n")
        return path

    def archive_entries(self) -> list[dict[str, Any]]:
        return [
            json.loads(path.read_text(encoding="utf-8"))
            for path in sorted(self.archive_dir.glob("*.json"))
            if path.name != "scores.jsonl"
        ]


PRIMARY_REPLAY_METRICS = (
    "episode_pass_rate",
    "turn_pass_rate",
    "intent_accuracy",
    "route_accuracy",
    "evidence_sufficiency",
    "average_retrieval_recall",
    "misconception_state_accuracy",
    "graph_execution_success",
)
TELEMETRY_REPLAY_METRICS = (
    "average_monitor_score",
)
STABILITY_PRIMARY_REPLAY_METRICS = (
    "episode_pass_at_k",
    "episode_pass_hat_k",
    "episode_consistency_rate",
    "episode_stability_score",
)
STABILITY_LOWER_IS_BETTER_METRICS = (
    "episode_unstable_case_count",
)


def aggregate_episode_metrics(
    results: Iterable[EpisodeResult],
    *,
    repeats: int = 1,
) -> dict[str, float]:
    rows = list(results)
    if not rows:
        raise EducationRSIError("cannot replay zero education episodes")
    if repeats < 1:
        raise EducationRSIError("repeats must be >= 1")
    if len(rows) % repeats:
        raise EducationRSIError("episode result count is not divisible by repeats")

    grouped: dict[str, list[EpisodeResult]] = {}
    for row in rows:
        grouped.setdefault(row.episode_id, []).append(row)
    if any(len(items) != repeats for items in grouped.values()):
        raise EducationRSIError("every episode must have the same repeat count")

    case_metrics: list[dict[str, float]] = []
    case_passes: list[list[bool]] = []
    for items in grouped.values():
        case_metrics.append(
            {
                key: round(
                    sum(float(item.metrics.get(key, 0.0)) for item in items)
                    / len(items),
                    6,
                )
                for key in items[0].metrics
            }
        )
        case_passes.append([bool(item.passed) for item in items])

    aggregated = {
        key: round(
            sum(case[key] for case in case_metrics) / len(case_metrics),
            6,
        )
        for key in case_metrics[0]
    }
    aggregated["episode_pass_rate"] = round(
        sum(sum(passes) / len(passes) for passes in case_passes) / len(case_passes),
        6,
    )
    if repeats > 1:
        pass_at_k = sum(any(passes) for passes in case_passes) / len(case_passes)
        pass_hat_k = sum(all(passes) for passes in case_passes) / len(case_passes)
        consistencies = [
            max(sum(passes), repeats - sum(passes)) / repeats
            for passes in case_passes
        ]
        unstable_count = sum(
            0 < sum(passes) < repeats for passes in case_passes
        )
        aggregated["episode_pass_at_k"] = round(pass_at_k, 6)
        aggregated["episode_pass_hat_k"] = round(pass_hat_k, 6)
        aggregated["episode_consistency_rate"] = round(
            sum(consistencies) / len(consistencies), 6
        )
        aggregated["episode_unstable_case_count"] = float(unstable_count)
        aggregated["episode_stability_score"] = round(
            1.0 - unstable_count / len(case_passes), 6
        )
    else:
        aggregated["episode_pass_at_k"] = aggregated["episode_pass_rate"]
        aggregated["episode_pass_hat_k"] = aggregated["episode_pass_rate"]
        aggregated["episode_consistency_rate"] = 1.0
        aggregated["episode_unstable_case_count"] = 0.0
        aggregated["episode_stability_score"] = 1.0
    return aggregated


class EducationPolicyReplayRunner:
    """Run baseline and candidate policy over the same episode specs."""

    def __init__(
        self,
        *,
        episode_specs: Iterable[EpisodeSpec],
        workspace: Path,
        index_path: Path,
        reports_root: Path,
        baseline_policy: EducationPolicy,
        candidate_policy: EducationPolicy,
        repeats: int = 1,
    ):
        self.episode_specs = list(episode_specs)
        self.workspace = Path(workspace)
        self.index_path = Path(index_path)
        self.reports_root = Path(reports_root)
        self.baseline_policy = baseline_policy
        self.candidate_policy = candidate_policy
        self.repeats = repeats
        if not self.episode_specs:
            raise EducationRSIError("policy replay requires at least one episode")
        if self.repeats < 1:
            raise EducationRSIError("policy replay requires repeats >= 1")

    async def _run_arm(
        self,
        label: str,
        policy: EducationPolicy,
    ) -> list[EpisodeResult]:
        results: list[EpisodeResult] = []
        for spec in self.episode_specs:
            for repeat_index in range(self.repeats):
                repeat_label = f"repeat-{repeat_index + 1}"
                runner = EducationEpisodeRunner(
                    policy=policy,
                    workspace=self.workspace,
                    index_path=self.index_path,
                    profile_root=(
                        self.reports_root / label / "profiles" / repeat_label
                    ),
                    monitor_root=(
                        self.reports_root / label / "monitor" / repeat_label
                    ),
                )
                results.append(await runner.run(spec))
        return results

    async def replay(self) -> tuple[dict[str, float], dict[str, float]]:
        baseline_results = await self._run_arm("baseline", self.baseline_policy)
        candidate_results = await self._run_arm("candidate", self.candidate_policy)
        baseline_metrics = aggregate_episode_metrics(
            baseline_results,
            repeats=self.repeats,
        )
        candidate_metrics = aggregate_episode_metrics(
            candidate_results,
            repeats=self.repeats,
        )
        return baseline_metrics, candidate_metrics


def compare_policy_replay(
    baseline: dict[str, float],
    candidate: dict[str, float],
) -> tuple[list[str], list[str], str]:
    improvements: list[str] = []
    regressions: list[str] = []
    tolerance = 1e-9
    for metric in PRIMARY_REPLAY_METRICS:
        base = float(baseline.get(metric, 0.0))
        cand = float(candidate.get(metric, 0.0))
        if cand > base + tolerance:
            improvements.append(metric)
        elif cand < base - tolerance:
            regressions.append(metric)

    for metric in TELEMETRY_REPLAY_METRICS:
        base = float(baseline.get(metric, 0.0))
        cand = float(candidate.get(metric, 0.0))
        if cand > base + tolerance:
            improvements.append(metric)
        elif cand < base - tolerance:
            regressions.append(metric)

    for metric in STABILITY_PRIMARY_REPLAY_METRICS:
        base = float(baseline.get(metric, 0.0))
        cand = float(candidate.get(metric, 0.0))
        if cand > base + tolerance:
            improvements.append(metric)
        elif cand < base - tolerance:
            regressions.append(metric)

    for metric in STABILITY_LOWER_IS_BETTER_METRICS:
        base = float(baseline.get(metric, 0.0))
        cand = float(candidate.get(metric, 0.0))
        if cand < base - tolerance:
            improvements.append(metric)
        elif cand > base + tolerance:
            regressions.append(metric)

    if regressions:
        decision = REJECTED_DECISION
    elif improvements:
        decision = CANDIDATE_DECISION
    else:
        decision = TIE_DECISION
    return improvements, regressions, decision


class EducationRSIReplay:
    """End-to-end candidate proposal, replay and store update."""

    def __init__(
        self,
        *,
        monitor_scores: Iterable[dict[str, Any]],
        episode_specs: Iterable[EpisodeSpec],
        workspace: Path,
        index_path: Path,
        experiment_root: Path,
        store: EducationPolicyCandidateStore,
        baseline_policy: EducationPolicy | None = None,
        repeats: int = 1,
    ):
        self.monitor_scores = list(monitor_scores)
        self.episode_specs = list(episode_specs)
        self.workspace = Path(workspace)
        self.index_path = Path(index_path)
        self.experiment_root = Path(experiment_root)
        self.store = store
        self.baseline_policy = baseline_policy or EducationPolicy()
        self.repeats = repeats

    async def run(self) -> EducationPolicyCandidate:
        candidate = derive_education_policy_candidate(
            self.monitor_scores,
            current_policy=self.baseline_policy,
        )
        if candidate is None:
            raise EducationRSIError(
                "monitor scores did not contain enough evidence for a safe policy patch"
            )
        self.store.propose(candidate)

        replay_runner = EducationPolicyReplayRunner(
            episode_specs=self.episode_specs,
            workspace=self.workspace,
            index_path=self.index_path,
            reports_root=self.experiment_root / candidate.candidate_id,
            baseline_policy=self.baseline_policy,
            candidate_policy=candidate_policy_from(candidate),
            repeats=self.repeats,
        )
        baseline_metrics, candidate_metrics = await replay_runner.replay()
        improvements, regressions, decision = compare_policy_replay(
            baseline_metrics,
            candidate_metrics,
        )
        candidate.status = decision
        candidate.decision = decision
        candidate.baseline_metrics = baseline_metrics
        candidate.candidate_metrics = candidate_metrics
        candidate.improvements = improvements
        candidate.regressions = regressions

        report_path = (
            self.experiment_root
            / candidate.candidate_id
            / "replay_report.json"
        )
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(
                candidate.to_dict(),
                ensure_ascii=False,
                indent=2,
                default=str,
            ) + "\n",
            encoding="utf-8",
        )
        candidate = self.store.record_replay(
            candidate,
            replay_report_path=report_path,
        )
        return candidate


def candidate_policy_from(candidate: EducationPolicyCandidate) -> EducationPolicy:
    return EducationPolicy.from_dict(candidate.candidate_policy)


def render_education_rsi_candidate(candidate: EducationPolicyCandidate) -> str:
    lines = [
        "# Education Policy RSI Candidate",
        "",
        f"- Candidate: `{candidate.candidate_id}`",
        f"- Status: `{candidate.status}`",
        f"- Decision: `{candidate.decision}`",
        f"- Source flags: `{candidate.source_flags}`",
        "",
        "## Policy Changes",
        "",
        "| Field | Old | New |",
        "|---|---:|---:|",
    ]
    for key, change in candidate.changes.items():
        lines.append(f"| `{key}` | {change['old']} | {change['new']} |")
    lines.extend(["", "## Rationale", "", candidate.rationale, ""])
    if candidate.baseline_metrics:
        lines.extend(
            [
                "## Replay Metrics",
                "",
                "| Metric | Baseline | Candidate |",
                "|---|---:|---:|",
            ]
        )
        for key in sorted(candidate.baseline_metrics):
            lines.append(
                f"| `{key}` | {candidate.baseline_metrics[key]:.4f} | "
                f"{candidate.candidate_metrics.get(key, 0.0):.4f} |"
            )
    lines.extend(
        [
            "",
            "A candidate is still inactive until `education-rsi approve --confirm`.",
        ]
    )
    return "\n".join(lines) + "\n"
