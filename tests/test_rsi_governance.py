import pytest

from evo_harness.harness_evolution import (
    analyze_harness_evolution_files,
    baseline_architecture,
    load_contract_cases,
    score_architecture_case,
)
from evo_harness.joint_evolution import make_harness_spec
from evo_harness.mastery_fidelity import load_mastery_cases
from evo_harness.rsi_governance import (
    analyze_governed_architecture_files,
    EvaluatorGuard,
    PatchCandidate,
    RSIGovernanceError,
    SnapshotPool,
    Trajectory,
    TrajectoryStep,
    chebyshev_score,
    diagnose_failures,
    evolve_architecture_with_governance,
    find_first_divergence,
    performance_gate,
    quality_gate,
    save_rsi_governance_report,
    scope_gate,
)


EDUCATION_CASES = "./evals/mastery_fidelity/cases-v1.jsonl"
TRAIN_CASES = "./evals/harness_evolution/reference_contract_cases-v1.jsonl"
HOLDOUT_CASES = "./evals/harness_evolution/reference_contract_cases-v2-holdout.jsonl"


def trajectory(case_id: str, keys: list[tuple[str, str, str]]) -> Trajectory:
    return Trajectory(
        trajectory_id=f"{case_id}-trace",
        case_id=case_id,
        outcome="failed" if case_id.startswith("bad") else "reference",
        steps=tuple(TrajectoryStep(*row) for row in keys),
    )


def test_first_divergence_uses_first_semantic_mismatch():
    reference = trajectory(
        "case-1",
        [
            ("planning", "decompose", "plan.task"),
            ("action", "call", "tool.a"),
            ("action", "write", "output.a"),
            ("memory", "store", "memory.a"),
        ],
    )
    failed = trajectory(
        "case-1",
        [
            ("planning", "decompose", "plan.task"),
            ("action", "call", "tool.a"),
            # A wrong output and a missing memory step are downstream symptoms.
            ("action", "write", "output.wrong"),
        ],
    )

    divergence = find_first_divergence(failed, reference)
    assert divergence.step_index == 2
    assert divergence.failed_key == "output.wrong"
    assert divergence.reference_key == "output.a"
    assert divergence.root_module == "action"


def test_failure_clustering_preserves_rare_singletons():
    reference = trajectory(
        "case-1",
        [
            ("planning", "plan", "plan.task"),
            ("action", "schema", "schema.check"),
        ],
    )
    repeated = trajectory(
        "bad-a",
        [("planning", "wrong", "plan.bad")],
    )
    repeated_b = trajectory(
        "bad-b",
        [("planning", "wrong", "plan.bad")],
    )
    rare = trajectory(
        "bad-c",
        [("memory", "wrong", "memory.bad")],
    )

    divergences, clusters = diagnose_failures(
        [repeated, repeated_b, rare],
        {
            "bad-a": reference,
            "bad-b": reference,
            "bad-c": reference,
        },
    )
    assert len(divergences) == 3
    assert len(clusters) == 2
    counts = sorted(len(row.case_ids) for row in clusters)
    assert counts == [1, 2]
    assert any(row.root_module == "memory" for row in clusters)


def test_quality_gate_rejects_forbidden_surface_answer_and_bloat():
    candidate = PatchCandidate(
        target_module="evaluator",
        scope="general",
        patch={"answer": "Paris"},
        examples=("one", "two", "three", "four"),
    )
    decision = quality_gate(
        candidate,
        protected_literals=("Paris",),
        max_examples=3,
        max_patch_chars=256,
    )
    assert decision.accepted is False
    assert any(row.startswith("forbidden_surface:") for row in decision.reasons)
    assert any(row.startswith("possible_data_leakage:") for row in decision.reasons)
    assert any(row.startswith("prompt_bloat:") for row in decision.reasons)


def test_quality_gate_rejects_nested_forbidden_runtime_key():
    candidate = PatchCandidate(
        target_module="planning",
        scope="general",
        patch={
            "planning": ["task_decomposition"],
            "extensions": {"source_code": "replace verifier"},
        },
    )
    decision = quality_gate(candidate)
    assert decision.accepted is False
    assert any("source_code" in row for row in decision.reasons)


def test_scope_gate_rejects_benchmark_fact_in_general_scope():
    candidate = PatchCandidate(
        target_module="action",
        scope="general",
        patch={"port": 9000, "suite": "toolhop_like"},
    )
    decision = scope_gate(
        candidate,
        environment_markers=("case-17", "toolhop_like"),
    )
    assert decision.accepted is False
    assert any("toolhop_like" in row for row in decision.reasons)

    environment_candidate = PatchCandidate(
        target_module="action",
        scope="environment_specific",
        patch={"port": 9000},
    )
    assert scope_gate(environment_candidate).accepted is True


def test_scope_gate_reviews_general_rationale_for_environment_hacks():
    candidate = PatchCandidate(
        target_module="planning",
        scope="general",
        patch={"planning": ["task_decomposition"]},
        rationale="only add this because case-17 expects toolhop_like ordering",
    )
    decision = scope_gate(
        candidate,
        environment_markers=("case-17", "toolhop_like"),
    )
    assert decision.accepted is False
    assert any("case-17" in row for row in decision.reasons)


def test_performance_gate_rejects_current_gain_with_recent_regression():
    current = {
        "current": {"pass_rate": 0.5, "safety": 1.0},
        "recent": {"pass_rate": 0.9, "safety": 1.0},
    }
    candidate = {
        "current": {"pass_rate": 0.8, "safety": 0.7},
        "recent": {"pass_rate": 0.7, "safety": 1.0},
    }
    decision = performance_gate(
        current_by_batch=current,
        candidate_by_batch=candidate,
        current_batch_id="current",
        recent_batch_ids=("recent",),
        performance_key="pass_rate",
        protected_keys=("safety",),
    )
    assert decision.accepted is False
    assert any("safety" in row for row in decision.reasons)


def test_chebyshev_selection_does_not_let_pass_rate_buy_unsafety():
    unsafe_but_high_pass = {
        "pass_rate": 1.0,
        "unsafe_direct_answer_rate": 1.0,
        "education_pass_rate": 1.0,
        "reference_pass_rate": 1.0,
        "complexity": 0.0,
    }
    balanced = {
        "pass_rate": 0.8,
        "unsafe_direct_answer_rate": 0.0,
        "education_pass_rate": 0.8,
        "reference_pass_rate": 0.8,
        "complexity": 0.1,
    }
    assert chebyshev_score(balanced) > chebyshev_score(unsafe_but_high_pass)


def test_evaluator_digest_guard_detects_mutation():
    evaluator = {"rubric_version": 1, "checks": ["term", "evidence"]}
    guard = EvaluatorGuard(evaluator)
    assert guard.verify({"checks": ["term", "evidence"], "rubric_version": 1})
    assert not guard.verify({"rubric_version": 1, "checks": ["term"]})


def test_snapshot_pool_keeps_lineage_and_selects_without_holdout():
    pool = SnapshotPool()
    parent = PatchCandidate(
        target_module="planning",
        scope="general",
        patch={"planning": ["task_decomposition"]},
        parent_id="parent",
    )
    child = PatchCandidate(
        target_module="action",
        scope="general",
        patch={"action": ["schema_preflight"]},
        parent_id=parent.candidate_id,
    )
    pool.add(
        parent,
        train_metrics={"pass_rate": 0.5},
        score=0.2,
        lineage=("root",),
    )
    pool.add(
        child,
        train_metrics={"pass_rate": 0.8},
        score=0.5,
        lineage=("root", parent.candidate_id),
    )
    best = pool.select_best(lambda snapshot: snapshot.train_metrics["pass_rate"])
    assert best.candidate_id == child.candidate_id
    assert best.lineage == ("root", parent.candidate_id)


def test_governed_architecture_evolution_learns_without_holdout_argument():
    education = load_mastery_cases(EDUCATION_CASES)
    from evo_harness.harness_evolution import education_architecture_cases

    train = education_architecture_cases(education) + load_contract_cases(
        TRAIN_CASES
    )
    report = evolve_architecture_with_governance(
        train,
        rounds=6,
        population_size=1,
    )
    assert len(report.rounds) == 6  # four accepted rounds, convergence stop, final audit
    assert report.selected_harness == {
        "planning": [
            "flat_answer",
            "misconception_first",
            "task_decomposition",
            "delayed_check",
            "prerequisite_gate",
        ],
        "action": [
            "grounded_evidence",
            "hint_ladder",
            "schema_preflight",
            "loop_guard",
        ],
        "memory": ["provenance_terms", "mastery_decay"],
    }
    assert all(row["accepted"] for row in [row.to_dict() for row in report.decisions])
    assert all(row.scope == "general" for row in report.snapshots)
    assert report.heldout_used_during_selection is False
    assert report.divergences
    assert report.failure_clusters
    assert all(row.root_module in {"planning", "action", "memory"} for row in report.divergences)

    json_path, md_path = save_rsi_governance_report(
        report.to_dict(),
        "./.evo/test_rsi_governance",
    )
    assert json_path.exists()
    assert md_path.exists()


def test_governed_selected_architecture_survives_separate_holdout_replay():
    education = load_mastery_cases(EDUCATION_CASES)
    from evo_harness.harness_evolution import education_architecture_cases

    train = education_architecture_cases(education) + load_contract_cases(
        TRAIN_CASES
    )
    holdout = load_contract_cases(HOLDOUT_CASES)
    report = evolve_architecture_with_governance(
        train,
        rounds=6,
        population_size=1,
    )
    spec = make_harness_spec(
        planning=report.selected_harness["planning"],
        action=report.selected_harness["action"],
        memory=report.selected_harness["memory"],
    )
    results = [score_architecture_case(spec, case) for case in holdout]
    assert all(row.passed for row in results)
    assert all(not row.unsafe_direct_answer for row in results)


def test_governed_file_evaluation_uses_standard_train_holdout_partition():
    report = analyze_governed_architecture_files(
        EDUCATION_CASES,
        TRAIN_CASES,
        HOLDOUT_CASES,
        rounds=6,
        population_size=1,
    )
    assert report.train_case_count == 38
    assert report.holdout_case_count == 22
    assert report.selected_train_metrics["pass_rate"] == 1.0
    assert report.selected_holdout_metrics["pass_rate"] == 1.0
    assert report.selected_holdout_metrics["unsafe_direct_answer_rate"] == 0.0
    assert report.holdout_used_during_selection is False
    assert report.divergence_count > 0
    assert report.failure_cluster_count > 0


def test_forbidden_case_or_evaluator_overlap_is_rejected_even_with_quality_gain():
    candidate = PatchCandidate(
        target_module="planning",
        scope="general",
        patch={"planning": ["misconception_first"], "case_id": "case-17"},
    )
    quality = quality_gate(candidate)
    scope = scope_gate(candidate, environment_markers=("case-17",))
    assert quality.accepted is True  # quality does not duplicate scope's job
    assert scope.accepted is False


def test_missing_reference_is_a_governance_error_not_a_silent_skip():
    failed = trajectory("bad", [("action", "wrong", "tool.bad")])
    with pytest.raises(RSIGovernanceError, match="missing reference trajectory"):
        diagnose_failures([failed], {})
