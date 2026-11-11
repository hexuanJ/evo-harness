from evo_harness.context_fidelity import evaluate_compaction
from evo_harness.context import ContextManager


def test_compaction_fidelity_measures_lost_paths_numbers_and_quotes():
    manager = ContextManager(max_chars=400, observation_char_limit=20)
    before = [
        {"role": "system", "content": "policy"},
        {
            "role": "system",
            "content": "long context " * 40,
        },
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "call-1", "function": {"name": "fs_read"}}],
        },
        {
            "role": "tool",
            "content": '{"path":"edu/materials/cells.md","lines":24,"quote":"细胞核"}',
        },
        {"role": "tool", "content": "old intermediate observation one"},
        {"role": "tool", "content": "old intermediate observation two"},
        {"role": "tool", "content": "recent observation must remain"},
    ]
    result = manager.compact(before)
    fidelity = evaluate_compaction(before=before, after=result.messages)

    assert result.compacted is True
    assert fidelity.critical_entity_count > 0
    assert fidelity.critical_info_retention_rate < 1.0
    assert fidelity.lost_entities
    assert "recent observation must remain" in str(result.messages)


def test_compaction_fidelity_returns_perfect_when_required_entity_survives():
    before = [
        {"role": "tool", "content": "path=edu/materials/cells.md number=42"}
    ]
    after = [{"role": "tool", "content": "path=edu/materials/cells.md number=42"}]
    fidelity = evaluate_compaction(
        before=before,
        after=after,
        required_entities=["细胞核"],
    )
    assert fidelity.critical_info_retention_rate == 0.666667
    assert fidelity.lost_entities == ["细胞核"]
