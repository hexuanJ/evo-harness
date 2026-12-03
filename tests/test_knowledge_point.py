import json
import math
import time
import pytest

from evo_harness.knowledge_point import (
    KnowledgePointState,
    apply_answer,
    build_learner_state,
    effective_mastery,
    grade_answer,
    load_catalog,
    should_generate_quiz,
    validate_catalog,
    validate_generated_questions,
)
from evo_harness.pedagogy import BayesianKnowledgeTracing


MATERIAL = "光合作用是绿色植物利用光能，把二氧化碳和水转化成有机物，并释放氧气的过程。"
CATALOG = {
    "concept": "光合作用",
    "knowledge_points": [
        {
            "kp_id": "photosynthesis-define",
            "question_focus": "光合作用是什么",
            "key_terms": ["光能", "二氧化碳", "水", "有机物", "氧气"],
            "key_points": ["利用光能", "二氧化碳和水", "转化有机物", "释放氧气"],
            "common_misconceptions": ["光合作用只需要光"],
        }
    ],
}


class TestCatalogValidation:
    def test_valid_catalog_passes(self):
        problems = validate_catalog(CATALOG, MATERIAL)
        assert problems == []

    def test_key_term_not_in_material_rejected(self):
        bad = json.loads(json.dumps(CATALOG))
        bad["knowledge_points"][0]["key_terms"].append("不存在的词")
        problems = validate_catalog(bad, MATERIAL)
        assert any("not in material" in p for p in problems)

    def test_duplicate_kp_id_rejected(self):
        bad = json.loads(json.dumps(CATALOG))
        bad["knowledge_points"].append(dict(bad["knowledge_points"][0]))
        problems = validate_catalog(bad, MATERIAL)
        assert any("duplicate" in p for p in problems)


class TestEffectiveMastery:
    def test_no_confirmation_no_decay(self):
        st = KnowledgePointState(mastery=0.7, last_confirmed_at=None)
        assert effective_mastery(st, now=time.time()) == 0.7

    def test_30_days_halves_mastery(self):
        now = time.time()
        st = KnowledgePointState(mastery=0.8, last_confirmed_at=now - 30 * 86400)
        assert effective_mastery(st, now=now) == pytest.approx(0.4, abs=0.01)

    def test_never_exceeds_storage(self):
        now = time.time()
        st = KnowledgePointState(mastery=0.5, last_confirmed_at=now - 1)
        assert effective_mastery(st, now=now) <= 0.5


class TestShouldGenerateQuiz:
    def test_new_concept_always_triggers(self):
        result, reasons = should_generate_quiz(CATALOG, {}, now=time.time())
        assert result is True
        assert "photosynthesis-define" in reasons

    def test_all_mastered_no_quiz(self):
        now = time.time()
        states = {}
        for kp in CATALOG["knowledge_points"]:
            states[kp["kp_id"]] = KnowledgePointState(
                mastery=0.9, observations=3, last_confirmed_at=now
            )
        result, reasons = should_generate_quiz(CATALOG, states, now=now)
        assert result is False
        assert "all_mastered" in reasons

    def test_too_many_pending_blocks(self):
        result, reasons = should_generate_quiz(
            CATALOG, {}, now=time.time(), pending_count=3
        )
        assert result is False
        assert "too_many_pending" in reasons

    def test_low_mastery_triggers(self):
        now = time.time()
        states = {
            "photosynthesis-define": KnowledgePointState(
                mastery=0.3, observations=2, last_confirmed_at=now
            )
        }
        result, _ = should_generate_quiz(CATALOG, states, now=now)
        assert result is True


class TestGrading:
    def test_exact_answer_correct(self):
        grade = grade_answer(
            "光合作用利用光能，把二氧化碳和水转化成有机物，释放氧气",
            ["利用光能", "二氧化碳和水", "转化有机物", "释放氧气"],
        )
        assert grade["correct"] is True
        assert grade["coverage"] >= 0.6

    def test_wrong_answer_incorrect(self):
        grade = grade_answer(
            "光合作用就是呼吸作用",
            ["利用光能", "二氧化碳和水", "转化有机物", "释放氧气"],
        )
        assert grade["correct"] is False
        assert len(grade["missed_points"]) >= 3

    def test_synonym_co2_accepted(self):
        grade = grade_answer(
            "植物吸收CO2和水，利用光能制造有机物并释放氧气",
            ["利用光能", "二氧化碳和水", "释放氧气"],
        )
        assert grade["correct"] is True


class TestApplyAnswer:
    def test_correct_answer_updates_mastery_and_confirms(self):
        now = time.time()
        bkt = BayesianKnowledgeTracing()
        states = {}
        question = {"kp_id": "photosynthesis-define", "key_points": ["利用光能", "释放氧气"]}
        grade = grade_answer("植物利用光能释放氧气", question["key_points"])
        event = apply_answer(states, question, grade, bkt, now)

        st = states["photosynthesis-define"]
        assert st.observations == 1
        assert st.correct == 1
        assert st.last_confirmed_at == now
        assert st.mastery > 0.2  # should increase from default

    def test_wrong_answer_does_not_confirm(self):
        now = time.time()
        bkt = BayesianKnowledgeTracing()
        states = {}
        question = {"kp_id": "photosynthesis-define", "key_points": ["利用光能", "释放氧气"]}
        grade = grade_answer("不知道", question["key_points"])
        apply_answer(states, question, grade, bkt, now)

        st = states["photosynthesis-define"]
        assert st.observations == 1
        assert st.correct == 0
        assert st.last_confirmed_at is None  # not confirmed
        assert len(st.missed_points) == 2


class TestBuildLearnerState:
    def test_empty_state_reports_no_record(self):
        state = build_learner_state({}, CATALOG, now=time.time())
        assert state["no_record_count"] == 1
        assert state["tracked"] == []

    def test_tracked_state_has_compact_fields(self):
        now = time.time()
        states = {
            "photosynthesis-define": KnowledgePointState(
                mastery=0.5, observations=2, correct=1,
                missed_points=["转化有机物"],
                last_confirmed_at=now,
            )
        }
        state = build_learner_state(states, CATALOG, now=now)
        assert len(state["tracked"]) == 1
        item = state["tracked"][0]
        assert item["mastery"] <= 0.5
        assert "转化有机物" in item["missed"]


class TestValidateGeneratedQuestions:
    def test_valid_question_kept(self):
        questions = [{
            "kp_id": "photosynthesis-define",
            "question": "光合作用需要什么？",
            "answer": "光能、二氧化碳和水",
            "key_points": ["利用光能", "二氧化碳和水"],
        }]
        kept, problems = validate_generated_questions(questions, CATALOG)
        assert len(kept) == 1
        assert problems == []

    def test_unknown_kp_id_rejected(self):
        questions = [{"kp_id": "nonexistent", "key_points": ["x"]}]
        kept, problems = validate_generated_questions(questions, CATALOG)
        assert len(kept) == 0
        assert any("unknown" in p for p in problems)

    def test_invented_key_points_rejected(self):
        questions = [{
            "kp_id": "photosynthesis-define",
            "key_points": ["自己编的要点"],
        }]
        kept, problems = validate_generated_questions(questions, CATALOG)
        assert len(kept) == 0
        assert any("not in catalog" in p for p in problems)
