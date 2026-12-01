from evo_harness.rsi_effectiveness import (
    RSIEffectivenessReport,
    run_rsi_effectiveness,
    render_rsi_effectiveness,
    save_rsi_effectiveness_report,
)


EDU = "./evals/mastery_fidelity/cases-v1.jsonl"
TRAIN = "./evals/harness_evolution/reference_contract_cases-v1.jsonl"
HOLDOUT = "./evals/harness_evolution/reference_contract_cases-v2-holdout.jsonl"


def test_multi_seed_rsi_produces_stable_architecture():
    report = run_rsi_effectiveness(
        EDU, TRAIN, HOLDOUT,
        seeds=[42, 123],
        rounds=6,
        population_size=1,
    )
    assert report.architecture_stable is True
    assert len(report.runs) == 2
    assert report.mean_holdout_pass == 1.0
    assert report.rsi_lift_pass > 0.4  # education_scaffold baseline ~45.5%, selected 100%
    assert report.rsi_lift_unsafe == -1.0

    caps = report.consistent_capabilities
    assert "misconception_first" in caps["planning"]
    assert "grounded_evidence" in caps["action"]
    assert "provenance_terms" in caps["memory"]


def test_rsi_effectiveness_report_renders_and_saves():
    report = run_rsi_effectiveness(
        EDU, TRAIN, HOLDOUT,
        seeds=[42],
        rounds=6,
        population_size=1,
    )
    rendered = render_rsi_effectiveness(report)
    assert "RSI lift" in rendered
    assert "Architecture stable" in rendered

    json_path, md_path = save_rsi_effectiveness_report(
        report, "./.evo/test_rsi_effectiveness"
    )
    assert json_path.exists()
    assert md_path.exists()
