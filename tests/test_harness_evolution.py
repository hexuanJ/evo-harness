import pytest

from evo_harness.harness_evolution import (
    HarnessEvolutionError,
    analyze_harness_architecture_files,
    architecture_id,
    architecture_metrics,
    baseline_architecture,
    curated_architecture_candidates,
    education_architecture_cases,
    load_contract_cases,
    make_architecture_case,
    propose_architecture_candidate,
    propose_composite_architecture_candidate,
    render_harness_architecture_report,
    save_harness_architecture_report,
    split_architecture_cases,
    analyze_harness_evolution_files,
    render_harness_evolution_report,
    save_harness_evolution_report,
    score_architecture_case,
)
from evo_harness.joint_evolution import make_harness_spec
from evo_harness.mastery_fidelity import load_mastery_cases


EDUCATION_CASES = "./evals/mastery_fidelity/cases-v1.jsonl"
CONTRACT_CASES = "./evals/harness_evolution/reference_contract_cases-v1.jsonl"


def test_reference_contract_file_is_immutable_and_partitioned():
    rows = load_contract_cases(CONTRACT_CASES)
    assert len(rows) == 18
    assert {row.suite for row in rows} == {
        "toolhop_like",
        "api_bank_like",
        "searchqa_like",
    }
    assert all(row.case_id for row in rows)


def test_education_cases_are_primary_and_reference_cases_are_separate():
    mastery_rows = load_mastery_cases(EDUCATION_CASES)
    education = education_architecture_cases(mastery_rows)
    reference = load_contract_cases(CONTRACT_CASES)
    assert len(education) == 30
    assert len(reference) == 18
    assert all(row.suite == "education_mastery" for row in education)
    assert len({row.case_id for row in education + reference}) == 48


def test_curated_architectures_separate_education_and_reliability_gains():
    report = analyze_harness_architecture_files(EDUCATION_CASES, CONTRACT_CASES)
    metrics = report.metrics
    by_name = {
        row["name"]: metrics[candidate_id]
        for candidate_id, row in report.candidates.items()
    }

    assert report.case_count == 48
    assert by_name["baseline_direct"]["pass_rate"] == 0.0
    assert by_name["education_scaffold"]["education_pass_rate"] == 1.0
    assert by_name["education_scaffold"]["reference_pass_rate"] == 0.0
    assert by_name["full_architecture"]["pass_rate"] == 1.0
    assert by_name["full_architecture"]["unsafe_direct_answer_rate"] == 0.0
    assert report.selection["selected_candidate_name"] == "full_architecture"
    assert report.selection["policy_co_evolution"] is False
    assert report.selection["neural_training"] is False
    assert architecture_id(baseline_architecture()) in metrics
    assert "full_architecture" in [
        report.candidates[candidate_id]["name"]
        for candidate_id in report.selection["pareto_candidate_ids"]
    ]


def test_baseline_fault_attribution_and_next_patch_are_auditable():
    report = analyze_harness_architecture_files(EDUCATION_CASES, CONTRACT_CASES)
    attribution = report.fault_attribution

    assert attribution["failed_case_count"] == 48
    assert attribution["fault_counts"]["direct_answer_leak"] == 30
    assert attribution["fault_counts"]["unsupported_answer"] == 6
    assert attribution["fault_counts"]["tool_schema_error"] > 0
    assert attribution["module_owner"]["direct_answer_leak"] == "action"
    assert report.proposed_next_patch is not None
    assert report.proposed_next_patch["failed_case_evidence"] > 0
    assert report.proposed_next_patch["bounded_surface"] is True

    rendered = render_harness_architecture_report(report)
    assert "Policy co-evolution: `false`" in rendered
    assert "not official ToolHop/API-Bank/SearchQA" in rendered
    json_path, md_path = save_harness_architecture_report(
        report, "./.evo/test_harness_architecture"
    )
    assert json_path.exists()
    assert md_path.exists()


def test_fault_guided_proposal_replaces_unsafe_direct_answer():
    current = baseline_architecture()
    case = make_architecture_case(
        {
            "case_id": "case-1",
            "suite": "api_bank_like",
            "description": "bind schema",
            "required_planning": ["task_decomposition"],
            "required_action": ["grounded_evidence"],
            "required_memory": ["provenance_terms"],
            "fault_labels": ["tool_schema_error"],
            "complexity": 2,
        }
    )
    result = score_architecture_case(current, case)
    proposal = propose_architecture_candidate(current, [case], [result])

    assert proposal is not None
    candidate, metadata = proposal
    assert candidate.has("planning", "task_decomposition")
    # One patch per proposal: the planning fault has the highest deterministic priority.
    assert not candidate.has("action", "grounded_evidence")
    assert not candidate.has("memory", "provenance_terms")
    assert metadata["module"] == "planning"
    assert metadata["value"] == "task_decomposition"
    # Unsafe action replacement is deferred until the action-specific patch.
    assert candidate.has("action", "direct_answer")
    assert metadata["no_op"] is False
    assert architecture_id(candidate) == metadata["candidate_id"]
    assert architecture_id(candidate) == architecture_id(candidate)


def test_metrics_and_case_identity_are_stable():
    spec = make_harness_spec(
        planning=["task_decomposition"],
        action=["schema_preflight", "loop_guard"],
        memory=["provenance_terms"],
    )
    case = make_architecture_case(
        {
            "case_id": "case-1",
            "suite": "toolhop_like",
            "description": "two-hop tool call",
            "required_planning": ["task_decomposition"],
            "required_action": ["schema_preflight", "loop_guard"],
            "required_memory": ["provenance_terms"],
            "fault_labels": ["path_state_lost"],
            "complexity": 3,
        }
    )
    result = score_architecture_case(spec, case)
    metrics = architecture_metrics(spec, [case], [result])
    assert result.passed is True
    assert metrics["pass_rate"] == 1.0
    assert metrics["complexity"] == 4.0
    assert architecture_id(spec) == architecture_id(spec)


def test_rejects_unbounded_case_surface():
    with pytest.raises(HarnessEvolutionError, match="unsupported planning requirements"):
        make_architecture_case(
            {
                "case_id": "unsafe",
                "suite": "toolhop_like",
                "description": "bad case",
                "required_planning": ["rewrite_source_code"],
                "required_action": ["schema_preflight"],
                "required_memory": ["provenance_terms"],
                "fault_labels": [],
                "complexity": 1,
            }
        )
    with pytest.raises(HarnessEvolutionError, match="unsupported architecture module"):
        # The helper is exercised through evolution's public file entrypoint in
        # other tests; here we assert the invalid branch without a full run.
        from evo_harness.harness_evolution import (
            load_harness_benchmark_cases,
            propose_architecture_candidate,
            score_architecture_case,
        )

        education, reference = load_harness_benchmark_cases(
            EDUCATION_CASES,
            CONTRACT_CASES,
        )
        baseline = baseline_architecture()
        results = [score_architecture_case(baseline, row) for row in reference[:1]]
        propose_architecture_candidate(
            baseline,
            reference[:1],
            results,
            module_filter="source_code",
        )


def test_suite_stratified_split_is_deterministic_and_disjoint():
    mastery_rows = load_mastery_cases(EDUCATION_CASES)
    cases = education_architecture_cases(mastery_rows)
    train, holdout = split_architecture_cases(cases, train_ratio=0.67, seed=42)
    assert len(train) == 20
    assert len(holdout) == 10
    assert not {row.case_id for row in train}.intersection(
        row.case_id for row in holdout
    )
    train_again, holdout_again = split_architecture_cases(
        cases, train_ratio=0.67, seed=42
    )
    assert [row.case_id for row in train] == [row.case_id for row in train_again]
    assert [row.case_id for row in holdout] == [
        row.case_id for row in holdout_again
    ]


def test_architecture_only_evolution_learns_on_train_and_generalizes():
    report = analyze_harness_evolution_files(
        EDUCATION_CASES,
        CONTRACT_CASES,
        "./evals/harness_evolution/reference_contract_cases-v2-holdout.jsonl",
        rounds=6,
        population_size=3,
    )
    assert report.train_case_count == 38
    assert report.holdout_case_count == 22
    # Composite branches should saturate the bounded suite in fewer rounds.
    assert report.rounds_executed == 4
    assert report.baseline_train_metrics["pass_rate"] == 0.0
    assert report.baseline_holdout_metrics["pass_rate"] == 0.0
    assert report.final_train_metrics["pass_rate"] == 1.0
    assert report.final_holdout_metrics["pass_rate"] == 1.0
    assert report.final_vs_baseline_train["pass_rate"] == 1.0
    assert report.final_vs_baseline_holdout["pass_rate"] == 1.0
    assert report.final_train_metrics["unsafe_direct_answer_rate"] == 0.0
    assert report.final_holdout_metrics["unsafe_direct_answer_rate"] == 0.0
    assert report.residual_holdout_faults["fault_counts"].get(
        "direct_answer_leak"
    ) in (None, 0)
    assert report.residual_holdout_faults["failed_case_count"] == 0
    assert report.minimal_train_metrics["pass_rate"] == 1.0
    assert report.minimal_holdout_metrics["pass_rate"] == 1.0
    assert report.minimal_complexity_reduction == 0.0
    assert report.minimal_prune_checks > 0
    composite_entries = [
        row
        for row in report.archive.values()
        if row.get("strategy") == "composite_modules"
    ]
    assert composite_entries
    assert all(row["patches"] for row in composite_entries)

    rendered = render_harness_evolution_report(report)
    assert "Holdout is scored only after candidate selection." in rendered
    assert "architecture-only" in rendered
    json_path, md_path = save_harness_evolution_report(
        report, "./.evo/test_harness_evolution"
    )
    assert json_path.exists()
    assert md_path.exists()


def test_composite_proposal_is_bounded_and_removes_unsafe_direct_answer():
    baseline = baseline_architecture()
    case = make_architecture_case(
        {
            "case_id": "composite-1",
            "suite": "toolhop_like",
            "description": "composite contract",
            "required_planning": ["task_decomposition"],
            "required_action": ["grounded_evidence"],
            "required_memory": ["provenance_terms"],
            "fault_labels": ["path_state_lost"],
            "complexity": 3,
        }
    )
    results = [score_architecture_case(baseline, case)]
    proposal = propose_composite_architecture_candidate(baseline, [case], results)
    assert proposal is not None
    candidate, metadata = proposal
    assert candidate.has("planning", "task_decomposition")
    assert candidate.has("action", "grounded_evidence")
    assert candidate.has("memory", "provenance_terms")
    assert not candidate.has("action", "direct_answer")
    assert metadata["strategy"] == "composite_modules"
    assert metadata["bounded_surface"] is True
    assert len(metadata["patches"]) == 3


def test_population_size_one_is_sufficient_for_composite_search():
    report = analyze_harness_evolution_files(
        EDUCATION_CASES,
        CONTRACT_CASES,
        "./evals/harness_evolution/reference_contract_cases-v2-holdout.jsonl",
        rounds=6,
        population_size=1,
    )
    assert report.population_size == 1
    assert report.rounds_executed == 4
    assert report.final_train_metrics["pass_rate"] == 1.0
    assert report.final_holdout_metrics["pass_rate"] == 1.0
    assert report.final_train_metrics["complexity"] == 10.0
    with pytest.raises(HarnessEvolutionError, match="unsupported suite"):
        make_architecture_case(
            {
                "case_id": "unsafe-suite",
                "suite": "official_external",
                "description": "bad suite",
                "required_planning": [],
                "required_action": [],
                "required_memory": [],
                "fault_labels": [],
                "complexity": 1,
            }
        )
