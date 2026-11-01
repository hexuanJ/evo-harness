import json

from evo_harness.context import ContextManager


def test_compaction_preserves_tool_call_pairing():
    manager = ContextManager(max_chars=2_000, recent_messages_to_preserve=3)
    messages = [
        {"role": "system", "content": "system"},
        {"role": "user", "content": "task"},
    ]
    for i in range(10):
        messages.append(
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {"id": f"call-{i}", "function": {"name": "fs_read", "arguments": "{}"}}
                ],
            }
        )
        messages.append(
            {
                "role": "tool",
                "tool_call_id": f"call-{i}",
                "content": json.dumps({"ok": True, "data": {"content": "x" * 2_000}}),
            }
        )

    result = manager.compact(messages)

    assert result.compacted is True
    assert result.before_chars > 2_000
    assert result.after_chars < result.before_chars
    assert len(result.messages) == len(messages)
    for i, message in enumerate(result.messages):
        if message.get("role") == "tool":
            expected_id = messages[i]["tool_call_id"]
            assert message["tool_call_id"] == expected_id
    assert "[truncated by EvoHarness ContextManager]" in result.messages[3]["content"]


def test_compaction_is_noop_below_limit():
    messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    result = ContextManager(max_chars=10_000).compact(messages)
    assert result.compacted is False
    assert result.messages is messages
