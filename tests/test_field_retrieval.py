from evo_harness.field_retrieval import (
    FieldAwareReranker,
    FieldCoverage,
    build_learner_query,
    classify_chunk_role,
    compute_field_coverage,
    FIELD_SIGNAL_WORDS,
    ROLE_SIGNALS,
)
import pytest


def test_classify_chunk_role_definition():
    roles = classify_chunk_role("光合作用是绿色植物利用光能的过程", "光合作用")
    assert "definition" in roles


def test_classify_chunk_role_misconception():
    roles = classify_chunk_role("常见误解：光合作用只需要光", "光合作用")
    assert "misconception" in roles


def test_classify_chunk_role_process():
    roles = classify_chunk_role("首先二氧化碳进入叶绿体，然后转化成有机物", "光合作用")
    assert "process" in roles


def test_field_coverage_all_present():
    results = [
        {"content": "光合作用是植物利用光能的过程。好比工厂。首先二氧化碳转化。常见误解：只需要光。为什么？", "title": "光合"},
    ]
    fc = compute_field_coverage("光合作用", results, required_terms=["光能"])
    assert fc.definition is True
    assert fc.analogy is True
    assert fc.key_points is True
    assert fc.misconceptions is True
    assert fc.questions is True
    assert fc.essential_terms is True
    assert fc.coverage_ratio == 1.0


def test_field_coverage_missing_misconception():
    results = [
        {"content": "光合作用是植物利用光能的过程。", "title": "光合"},
    ]
    fc = compute_field_coverage("光合作用", results)
    assert fc.misconceptions is False
    assert fc.missing_fields is not None
    assert "misconceptions" in fc.missing_fields


def test_build_learner_query_with_misconceptions():
    q = build_learner_query("光合作用", misconceptions=["以为只需要光"], mastery=0.3)
    assert "以为只需" in q  # misconception signal added
    assert "定义" in q  # low mastery bias toward definitions


def test_build_learner_query_high_mastery():
    q = build_learner_query("光合作用", misconceptions=[], mastery=0.85)
    assert "过程" in q  # high mastery bias toward process/misconception content


def test_field_coverage_dict():
    fc = FieldCoverage(definition=True, analogy=False)
    d = fc.to_dict()
    assert d["covered_count"] == 1
    assert "misconceptions" in d["missing_fields"]
