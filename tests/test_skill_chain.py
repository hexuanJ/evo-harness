import pytest

from evo_harness.skills import (
    SkillChain,
    SkillChainStep,
    SkillRegistry,
    SkillValidationError,
)


@pytest.fixture
def registry(tmp_path):
    # Create minimal skill manifests for chain testing
    edu_dir = tmp_path / "skills" / "edu"
    edu_dir.mkdir(parents=True)
    for skill_id, name in [
        ("edu.explain-concept", "讲解"),
        ("edu.generate-quiz", "出题"),
        ("edu.delayed-retest", "延迟复测"),
    ]:
        d = edu_dir / skill_id.replace("edu.", "")
        d.mkdir()
        (d / "skill.json").write_json if False else (d / "skill.json").write_text(
            __import__("json").dumps({
                "id": skill_id,
                "version": "0.1.0",
                "name": name,
                "description": f"test {skill_id}",
                "scenario": "education",
                "instructions": "test instructions",
                "task_template": "test {concept}",
                "input_schema": {
                    "type": "object",
                    "properties": {"concept": {"type": "string"}},
                    "required": ["concept"],
                },
            })
        )
    return SkillRegistry(tmp_path / "skills")


def test_skill_chain_progression(registry):
    chain = SkillChain(
        "teaching-pipeline",
        registry,
        [
            SkillChainStep("edu.explain-concept", gate_mastery=0.60),
            SkillChainStep("edu.generate-quiz", gate_mastery=0.70),
            SkillChainStep("edu.delayed-retest", gate_mastery=0.80),
        ],
    )
    chain.start("光合作用", mastery=0.30)

    # Below gate 1 → cannot advance
    assert not chain.can_advance("光合作用")
    chain.advance("光合作用", mastery=0.55)
    assert not chain.can_advance("光合作用")

    # Pass gate 1 → advance to step 2
    chain.advance("光合作用", mastery=0.65)
    assert chain.can_advance("光合作用") is False  # gate 2 is 0.70
    chain.advance("光合作用", mastery=0.75)
    assert chain.can_advance("光合作用") is False  # gate 3 is 0.80

    # Pass gate 3 → complete
    chain.advance("光合作用", mastery=0.85)
    assert chain.is_complete("光合作用")
    report = chain.progress_report("光合作用")
    assert report["is_complete"] is True
    assert report["progress_ratio"] == 1.0
    assert len(report["completed_steps"]) == 3


def test_skill_chain_rejects_missing_skill(registry):
    with pytest.raises(SkillValidationError, match="missing skill"):
        SkillChain("bad", registry, [
            SkillChainStep("edu.nonexistent", gate_mastery=0.5),
        ])


def test_skill_chain_prevents_double_start(registry):
    chain = SkillChain("basic", registry, [
        SkillChainStep("edu.explain-concept", gate_mastery=0.5),
    ])
    chain.start("细胞", mastery=0.0)
    with pytest.raises(SkillValidationError, match="already in chain"):
        chain.start("细胞", mastery=0.0)
