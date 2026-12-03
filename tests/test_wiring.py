from evo_harness.education import material_path_for_concept

def test_unknown_concept_returns_none():
    assert material_path_for_concept("牛顿第三定律") is None

def test_known_concept_returns_material():
    assert material_path_for_concept("光合作用") is not None

def test_kp_module_is_imported_by_education():
    import evo_harness.education as E, inspect
    assert "knowledge_point" in inspect.getsource(E)

def test_field_retrieval_is_imported():
    from evo_harness.field_retrieval import compute_field_coverage
    assert callable(compute_field_coverage)

def test_load_catalog_for_concept():
    from evo_harness.knowledge_point import load_catalog_for_concept
    catalog = load_catalog_for_concept("光合作用")
    assert catalog is not None
    assert catalog["concept"] == "光合作用"
    assert len(catalog["knowledge_points"]) >= 1

def test_grade_answer_has_missed_constraint():
    from evo_harness.knowledge_point import grade_answer
    grade = grade_answer("不知道", ["利用光能", "释放氧气", "转化有机物", "吸收二氧化碳"])
    assert grade["correct"] is False
    assert len(grade["missed_points"]) >= 2

def test_learner_profile_has_kp_states():
    from evo_harness.education import LearnerProfile
    p = LearnerProfile(learner_id="test")
    assert hasattr(p, "kp_states")
    assert hasattr(p, "pending_questions")
    assert p.kp_states == {}
    assert p.pending_questions == []
