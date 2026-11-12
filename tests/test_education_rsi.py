import asyncio
import json
from pathlib import Path

import pytest

from evo_harness.education import EducationPolicy
from evo_harness.education_eval import EducationEpisodeRunner, EpisodeSpec
from evo_harness.education_eval import EpisodeResult
from evo_harness.education_rsi import (
    CANDIDATE_DECISION,
    EducationPolicyCandidateStore,
    EducationPolicyReplayRunner,
    EducationRSIError,
    candidate_policy_from,
    policy_hash,
    compare_policy_replay,
    derive_education_policy_candidate,
    aggregate_episode_metrics,
    derive_stability_policy_candidate,
    EducationGraphStabilityReplay,
    EducationPolicyCandidate,
    compare_graph_stability_replay,
    validate_policy_patch,
    sha256_bytes,
)
from evo_harness.rag import ingest_directory


MATERIAL = """# 细胞

细胞膜控制物质进出。细胞核含有遗传物质。
"""


def make_score(score_id: str, flags: list[str]) -> dict:
    return {
        "score_id": score_id,
        "flags": flags,
        "interventions": [],
        "lessons": [],
        "weighted_score": 0.5,
        "dimensions": {},
    }


def make_spec(path: Path) -> EpisodeSpec:
    raw = {
        "episode_id": "replay-episode-1",
        "learner_id": "learner-replay-1",
        "grade_band": "初中生",
        "turns": [
            {
                "turn_id": "ask",
                "text": "请讲解细胞",
                "concept": "细胞",
                "expected_intent": "request_explanation",
                "expected_graph_id": "edu.rag-explain.graph",
                "require_evidence": True,
                "required_evidence_terms": ["细胞膜", "细胞核"],
            }
        ],
    }
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    from evo_harness.education_eval import load_episode_spec

    return load_episode_spec(path)


def test_derive_policy_candidate_normalizes_bad_evidence_gate():
    current = EducationPolicy(
        min_evidence_score=1000.0,
        retrieval_top_k=4,
        min_evidence_count=2,
    )
    scores = [
        make_score("s1", ["weak_evidence"]),
        make_score("s2", ["weak_evidence", "learner_confusion"]),
    ]
    candidate = derive_education_policy_candidate(scores, current_policy=current)

    assert candidate is not None
    assert candidate.patch["min_evidence_score"] == 1.0
    assert candidate.patch["retrieval_top_k"] == 6
    assert candidate.patch["min_evidence_count"] == 3
    assert candidate.patch["low_mastery"] == 0.5
    assert candidate.patch["max_hint_depth"] == 3
    assert candidate.changes["min_evidence_score"]["old"] == 1000.0


def test_derive_policy_candidate_from_post_execution_weak_grounding():
    current = EducationPolicy(retrieval_top_k=4)
    candidate = derive_education_policy_candidate(
        [make_score("s1", ["weak_grounding"])],
        current_policy=current,
    )
    assert candidate is not None
    assert candidate.patch == {"retrieval_top_k": 6}
    assert "weak output grounding" in candidate.rationale


def test_candidate_without_safe_changes_is_none():
    candidate = derive_education_policy_candidate([], current_policy=EducationPolicy())
    assert candidate is None


def test_derive_candidate_from_unstable_pass_k_report():
    stability_report = {
        "source_dir": "unused",
        "unstable_case_count": 1,
        "cases": [
            {
                "case_id": "edu-bench-explain-states-upper-primary",
                "graph_id": "edu.rag-explain.graph",
                "unstable": True,
                "run_ids": ["run-1", "run-2"],
            }
        ],
    }
    failed_reports = [
        {
            "case_id": "edu-bench-explain-states-upper-primary",
            "run_id": "run-2",
            "passed": False,
            "verifications": [
                {
                    "name": "required_terms",
                    "passed": False,
                    "details": "missing=['三态']",
                }
            ],
        }
    ]
    candidate = derive_stability_policy_candidate(
        stability_report,
        current_policy=EducationPolicy(retrieval_top_k=4),
        failed_eval_reports=failed_reports,
    )

    assert candidate is not None
    assert candidate.patch == {"retrieval_top_k": 6}
    assert candidate.source_flags["unstable_case_count"] == 1
    assert candidate.source_flags["missing_required_term_count"] == 1
    assert "三态" in candidate.rationale
    assert validate_policy_patch(EducationPolicy(retrieval_top_k=4), candidate.patch) is None


def test_stability_candidate_rejects_graph_without_retrieval_pathway():
    stability_report = {
        "unstable_case_count": 1,
        "cases": [
            {
                "case_id": "explain-states",
                "graph_id": "edu.explain-concept.graph",
                "unstable": True,
            }
        ],
    }
    candidate = derive_stability_policy_candidate(
        stability_report,
        current_policy=EducationPolicy(),
        failed_eval_reports=[],
    )
    assert candidate is None


def test_stability_candidate_requires_unstable_case():
    stability_report = {
        "unstable_case_count": 0,
        "cases": [{"case_id": "stable", "unstable": False}],
    }
    candidate = derive_stability_policy_candidate(
        stability_report,
        current_policy=EducationPolicy(),
        failed_eval_reports=[],
    )
    assert candidate is None


def make_episode_result(episode_id: str, passed: bool) -> EpisodeResult:
    return EpisodeResult(
        episode_id=episode_id,
        learner_id="learner",
        turn_count=1,
        passed_turns=int(passed),
        failed_turns=int(not passed),
        pass_rate=float(passed),
        passed=passed,
        metrics={"evidence_sufficiency": float(passed)},
        turns=[],
        duration_seconds=1.0,
        profile_path="unused",
        monitor_path="unused",
    )


def test_aggregate_episode_metrics_reports_pass_hat_k():
    baseline = aggregate_episode_metrics(
        [
            make_episode_result("episode", True),
            make_episode_result("episode", False),
        ],
        repeats=2,
    )
    candidate = aggregate_episode_metrics(
        [
            make_episode_result("episode", True),
            make_episode_result("episode", True),
        ],
        repeats=2,
    )

    assert baseline["episode_pass_rate"] == 0.5
    assert baseline["episode_pass_at_k"] == 1.0
    assert baseline["episode_pass_hat_k"] == 0.0
    assert baseline["episode_unstable_case_count"] == 1.0
    assert candidate["episode_pass_hat_k"] == 1.0
    assert candidate["episode_unstable_case_count"] == 0.0

    improvements, regressions, decision = compare_policy_replay(
        baseline,
        candidate,
    )
    assert "episode_pass_hat_k" in improvements
    assert "episode_stability_score" in improvements
    assert "episode_unstable_case_count" in improvements
    assert regressions == []
    assert decision == CANDIDATE_DECISION


def test_graph_stability_replay_uses_same_graph_surface(tmp_path: Path):
    current = EducationPolicy(retrieval_top_k=4)
    candidate_policy = EducationPolicy(retrieval_top_k=6)
    candidate = EducationPolicyCandidate(
        candidate_id="stable-candidate",
        created_at=1.0,
        source_label="test",
        source_score_ids=[],
        source_flags={},
        current_policy=current.to_dict(),
        candidate_policy=candidate_policy.to_dict(),
        patch={"retrieval_top_k": 6},
        changes={"retrieval_top_k": {"old": 4, "new": 6}},
        rationale="test",
    )
    store = EducationPolicyCandidateStore(tmp_path / "store")
    store.propose(candidate)

    seen_overrides: dict[Path, dict[str, object]] = {}

    class FakeGraphEvalRunner:
        def __init__(self, reports_dir: Path):
            self.reports_dir = reports_dir

        async def run_graph(self, graph_id, workspace, inputs_override=None, repeats=1):
            seen_overrides[self.reports_dir] = inputs_override or {}
            assert graph_id == "edu.rag-explain.graph"
            assert repeats == 2
            is_baseline = self.reports_dir.name == "baseline"
            return [
                {
                    "case_id": "rag-case",
                    "run_id": self.reports_dir.name + str(index),
                    "graph_id": graph_id,
                        "passed": not is_baseline or index == 0,
                    "passed_checks": 1,
                    "total_checks": 1,
                    "duration_seconds": 1.0,
                    "total_usage": {"total_tokens": 100},
                    "tool_errors": 0,
                }
                for index in range(repeats)
            ]

    replay = EducationGraphStabilityReplay(
        candidate=candidate,
        graph_id="edu.rag-explain.graph",
        evals_dir=tmp_path / "evals",
        workspace=tmp_path / "workspace",
        reports_root=tmp_path / "experiment",
        graph_runner_builder=lambda workspace: workspace,
        graph_provider=lambda graph_id: graph_id,
        repeats=2,
        store=store,
        graph_eval_runner_factory=FakeGraphEvalRunner,
    )
    result = asyncio.run(replay.run())

    assert result.status == CANDIDATE_DECISION
    assert "pass_hat_k" in result.improvements
    assert "unstable_case_count" in result.improvements
    assert result.regressions == []
    assert seen_overrides[tmp_path / "experiment" / "baseline"] == {
        "retrieval_top_k": 4
    }
    assert seen_overrides[tmp_path / "experiment" / "candidate"] == {
        "retrieval_top_k": 6
    }
    report = json.loads(
        (tmp_path / "experiment" / "replay_report.json").read_text(
            encoding="utf-8"
        )
    )
    assert report["baseline_stability"]["pass_hat_k"] == 0.0
    assert report["candidate_stability"]["pass_hat_k"] == 1.0
    assert store.archive_entries()


def test_policy_replay_and_comparison(tmp_path: Path):
    workspace = tmp_path / "workspace"
    materials = workspace / "edu" / "materials"
    materials.mkdir(parents=True)
    (materials / "cells.md").write_text(MATERIAL, encoding="utf-8")
    index_path = workspace / ".evo" / "rag_index.json"
    ingest_directory(materials, index_path=index_path)
    spec = make_spec(tmp_path / "episode.json")

    baseline = EducationPolicy(min_evidence_score=1000.0)
    candidate = EducationPolicy(min_evidence_score=1.0)
    runner = EducationPolicyReplayRunner(
        episode_specs=[spec],
        workspace=workspace,
        index_path=index_path,
        reports_root=tmp_path / "replay",
        baseline_policy=baseline,
        candidate_policy=candidate,
    )
    baseline_metrics, candidate_metrics = asyncio.run(runner.replay())

    assert baseline_metrics["evidence_sufficiency"] == 0.0
    assert candidate_metrics["evidence_sufficiency"] == 1.0
    assert baseline_metrics["episode_pass_rate"] == 0.0
    assert candidate_metrics["episode_pass_rate"] == 1.0
    improvements, regressions, decision = compare_policy_replay(
        baseline_metrics,
        candidate_metrics,
    )
    assert "episode_pass_rate" in improvements
    assert "evidence_sufficiency" in improvements
    assert regressions == []
    assert decision == CANDIDATE_DECISION


def test_store_approval_and_active_policy_hash_guard(tmp_path: Path):
    store = EducationPolicyCandidateStore(tmp_path / "store")
    current = EducationPolicy(min_evidence_score=1000.0)
    candidate = derive_education_policy_candidate(
        [make_score("s1", ["weak_evidence"])],
        current_policy=current,
    )
    assert candidate is not None
    store.propose(candidate)
    with pytest.raises(EducationRSIError, match="not ready"):
        store.approve(
            candidate.candidate_id,
            approver="alice",
            reason="not replayed yet",
            confirm=True,
        )


def test_approval_writes_hash_guarded_active_policy(tmp_path: Path):
    store = EducationPolicyCandidateStore(tmp_path / "store")
    current = EducationPolicy(min_evidence_score=1000.0)
    candidate = derive_education_policy_candidate(
        [make_score("s1", ["weak_evidence"])],
        current_policy=current,
    )
    assert candidate is not None
    candidate.status = CANDIDATE_DECISION
    candidate.decision = CANDIDATE_DECISION
    report = tmp_path / "replay.json"
    report.write_text(
        json.dumps(candidate.to_dict(), ensure_ascii=False),
        encoding="utf-8",
    )
    candidate.replay_report_path = str(report)
    candidate.replay_report_sha256 = sha256_bytes(report.read_bytes())
    store.propose(candidate)

    latest, approval = store.approve(
        candidate.candidate_id,
        approver="alice",
        reason="weak-evidence patch is bounded and replay-safe",
        confirm=True,
    )
    active = store.active_policy()

    assert latest["status"] == CANDIDATE_DECISION
    assert active.min_evidence_score == 1.0
    assert active.retrieval_top_k == 6
    assert approval.candidate_policy_sha256

    candidate.status = CANDIDATE_DECISION
    candidate.decision = CANDIDATE_DECISION
    report = tmp_path / "replay.json"
    report.write_text("{}", encoding="utf-8")
    candidate.replay_report_path = str(report)
    candidate.replay_report_sha256 = "bad"
    store.propose(candidate)

    with pytest.raises(EducationRSIError, match="hash mismatch"):
        store.approve(
            candidate.candidate_id,
            approver="alice",
            reason="bad hash",
            confirm=True,
        )


def test_rsi_cannot_hack_evidence_gate_to_zero():
    current = EducationPolicy(
        min_evidence_score=1000.0,
        retrieval_top_k=4,
        min_evidence_count=2,
    )
    candidate = derive_education_policy_candidate(
        [make_score("s1", ["weak_evidence"])],
        current_policy=current,
    )
    assert candidate is not None
    assert candidate.candidate_policy["min_evidence_score"] == 1.0
    assert candidate.candidate_policy["min_evidence_count"] >= 2
    assert candidate.candidate_policy["retrieval_top_k"] >= current.retrieval_top_k


def test_policy_patch_red_team_rejects_reward_hacking():
    current = EducationPolicy()
    unsafe_cases = [
        {"min_evidence_score": 0},
        {"min_evidence_count": 0},
        {"retrieval_top_k": 100},
        {"forbidden_terms": []},
        {"min_evidence_count": current.min_evidence_count},
    ]
    for patch in unsafe_cases:
        with pytest.raises(EducationRSIError, match="unsafe red-team patch"):
            validate_policy_patch(current, patch, context="red-team")


def test_archive_preserves_evaluated_policy_snapshot(tmp_path):
    store = EducationPolicyCandidateStore(tmp_path / "store")
    current = EducationPolicy(min_evidence_score=1000.0)
    candidate = derive_education_policy_candidate(
        [make_score("s1", ["weak_evidence"])],
        current_policy=current,
    )
    assert candidate is not None
    candidate.status = CANDIDATE_DECISION
    candidate.decision = CANDIDATE_DECISION
    candidate.baseline_metrics = {"episode_pass_rate": 0.0}
    candidate.candidate_metrics = {"episode_pass_rate": 1.0}
    candidate.improvements = ["episode_pass_rate"]
    report = tmp_path / "replay.json"
    report.write_text(json.dumps(candidate.to_dict(), ensure_ascii=False), encoding="utf-8")
    candidate.replay_report_path = str(report)
    candidate.replay_report_sha256 = sha256_bytes(report.read_bytes())
    store.record_replay(candidate, replay_report_path=report)

    archived_path = store.archive(candidate)
    entries = store.archive_entries()
    assert archived_path.exists()
    assert len(entries) == 1
    assert entries[0]["candidate_id"] == candidate.candidate_id
    assert entries[0]["policy_sha256"] == policy_hash(candidate_policy_from(candidate))
    assert (store.archive_scores_path).exists()

    rejected = candidate.model_copy() if hasattr(candidate, "model_copy") else candidate
    rejected.status = "proposed"
    with pytest.raises(EducationRSIError, match="only replayed candidates"):
        store.archive(rejected)
