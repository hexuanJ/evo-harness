from evo_harness.skills import SkillRegistry, SkillChainStep
from evo_harness.skill_benchmark import (
    ChainBenchmarkCase,
    run_skill_chain_benchmark,
)
from pathlib import Path
import pytest


@pytest.fixture
def registry(tmp_path):
    import json
    edu_dir = tmp_path / "skills" / "edu"
    edu_dir.mkdir(parents=True)
    for skill_id, name in [
        ("edu.explain-concept", "讲解"),
        ("edu.generate-quiz", "出题"),
        ("edu.delayed-retest", "复测"),
    ]:
        d = edu_dir / skill_id.replace("edu.", "")
        d.mkdir()
        (d / "skill.json").write_text(json.dumps({
            "id": skill_id, "version": "0.1.0", "name": name,
            "description": f"test {skill_id}", "scenario": "education",
            "instructions": "test",
            "task_template": "test {concept}",
            "input_schema": {"type": "object", "properties": {"concept": {"type": "string"}}, "required": ["concept"]},
        }))
    return SkillRegistry(tmp_path / "skills")


CASES = [
    ChainBenchmarkCase("weak", "光合", initial_mastery=0.15, quality=0.3),
    ChainBenchmarkCase("strong", "细胞", initial_mastery=0.55, quality=0.7),
]


def test_skill_benchmark_produces_both_arms(registry):
    report = run_skill_chain_benchmark(registry, cases=CASES, max_turns=15)
    assert report.case_count == 2
    assert len(report.chained_results) == 2
    assert len(report.unchained_results) == 2
    assert report.summary["chained"]["count"] == 2
    assert report.summary["unchained"]["count"] == 2


def test_chained_reaches_target_more_often(registry):
    report = run_skill_chain_benchmark(registry, cases=CASES, max_turns=15)
    assert report.summary["chained"]["reached_target_rate"] >= report.summary["unchained"]["reached_target_rate"]


def test_chained_has_fewer_or_equal_wasted_turns(registry):
    report = run_skill_chain_benchmark(registry, cases=CASES, max_turns=15)
    assert report.summary["chained"]["total_wasted_turns"] <= report.summary["unchained"]["total_wasted_turns"]


def test_chained_higher_or_equal_mastery(registry):
    report = run_skill_chain_benchmark(registry, cases=CASES, max_turns=15)
    assert report.summary["chained"]["avg_final_mastery"] >= report.summary["unchained"]["avg_final_mastery"]


def test_skill_difficulty_adaptive_rendering(tmp_path):
    import json
    skill_dir = tmp_path / "skills" / "edu" / "explain"
    skill_dir.mkdir(parents=True)
    (skill_dir / "skill.json").write_text(json.dumps({
        "id": "test.adaptive", "version": "0.1.0", "name": "adaptive",
        "description": "test", "scenario": "education", "instructions": "test",
        "task_template": "default: {concept}",
        "input_schema": {"type": "object", "properties": {"concept": {"type": "string"}}, "required": ["concept"]},
        "difficulty_variants": {
            "remedial": "step by step: {concept}",
            "advanced": "deep analysis: {concept}"
        }
    }))
    from evo_harness.skills import SkillRegistry
    reg = SkillRegistry(tmp_path / "skills")
    skill = reg.get("test.adaptive")
    
    assert skill.difficulty_band(0.2) == "remedial"
    assert skill.difficulty_band(0.5) == "standard"
    assert skill.difficulty_band(0.9) == "advanced"
    
    result = skill.render_adaptive_task({"concept": "光合"}, learner_mastery=0.2)
    assert result == "step by step: 光合"
    result = skill.render_adaptive_task({"concept": "光合"}, learner_mastery=0.9)
    assert result == "deep analysis: 光合"
    # Falls back to default for standard band
    result = skill.render_adaptive_task({"concept": "光合"}, learner_mastery=0.5)
    assert result == "default: 光合"
