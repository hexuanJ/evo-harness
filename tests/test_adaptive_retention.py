from evo_harness.pedagogy import AdaptiveRetentionScheduler


def test_first_recall_uses_base_interval():
    s = AdaptiveRetentionScheduler(base_interval=3)
    s.schedule_concept("光合", at_turn=0, initial_mastery=0.70)
    assert s.schedule["光合"]["due_turn"] == 3
    assert s.due("光合", current_turn=2) is False
    assert s.due("光合", current_turn=3) is True


def test_successful_recall_grows_interval():
    s = AdaptiveRetentionScheduler(base_interval=3)
    s.schedule_concept("细胞", at_turn=0, initial_mastery=0.90)
    # First recall: interval stays at base
    s.record("细胞", correct=True, transferred=True, mastery=0.90)
    assert s.schedule["细胞"]["repetitions"] == 1
    assert s.schedule["细胞"]["interval"] == 3
    # Second recall: interval grows to base * 3
    s.record("细胞", correct=True, transferred=True, mastery=0.90)
    assert s.schedule["细胞"]["repetitions"] == 2
    assert s.schedule["细胞"]["interval"] == 9  # base * 3


def test_failed_recall_resets_interval_and_decreases_ease():
    s = AdaptiveRetentionScheduler(base_interval=3, ease_floor=1.3)
    s.schedule_concept("分数", at_turn=0, initial_mastery=0.40)
    initial_ease = s.schedule["分数"]["ease"]

    s.record("分数", correct=False, transferred=False, mastery=0.30)
    assert s.schedule["分数"]["repetitions"] == 0
    assert s.schedule["分数"]["interval"] == 3  # reset
    assert s.schedule["分数"]["ease"] < initial_ease


def test_ease_maps_from_bkt_mastery():
    s = AdaptiveRetentionScheduler(ease_floor=1.3, ease_ceiling=2.5)
    assert s._ease_from_mastery(0.0) == 1.3
    assert s._ease_from_mastery(1.0) == 2.5
    assert s._ease_from_mastery(0.5) == 1.9
    assert s._ease_from_mastery(0.85) == pytest.approx(2.32, abs=0.01)


def test_well_mastered_due_later_than_struggling():
    s = AdaptiveRetentionScheduler(base_interval=3)
    s.schedule_concept("强项", at_turn=0, initial_mastery=0.90)
    s.schedule_concept("弱项", at_turn=0, initial_mastery=0.30)

    # Simulate two successful recalls for 强项
    s.record("强项", correct=True, transferred=True, mastery=0.92)
    s.record("强项", correct=True, transferred=True, mastery=0.90)

    # One failure for 弱项
    s.record("弱项", correct=False, transferred=False, mastery=0.25)

    # 强项 should be due later than 弱项
    strong_due = s.next_due_in("强项", current_turn=5)
    weak_due = s.next_due_in("弱项", current_turn=5)
    assert strong_due > weak_due or weak_due == 0  # weak is due now or sooner


import pytest
