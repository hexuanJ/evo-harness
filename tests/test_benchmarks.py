from pathlib import Path

from evo_harness.benchmarks import (
    BenchmarkItem,
    HotpotQABenchmark,
    exact_match,
    extract_final_answer,
    normalize_answer,
    prepare_hotpot_case,
    token_f1,
)
from evo_harness.loop import AgentRunResult


def test_extract_final_answer_prefers_marker():
    raw = "Reasoning...\nFINAL_ANSWER: The Beatles\n"
    assert extract_final_answer(raw) == "The Beatles"


def test_hotpotqa_metrics_match_official_normalization():
    assert exact_match("The Beatles", "the Beatles") == 1.0
    assert exact_match("a cat", "cat") == 1.0
    assert token_f1("the cat sat", "cat sat") > 0.9
    assert token_f1("dog", "cat") == 0.0
    assert normalize_answer("The Cat!") == ["cat"]


def test_prepare_case_creates_isolated_context_workspace(tmp_path: Path):
    item = BenchmarkItem(
        id="case-1",
        question="q",
        answer="a",
        level="hard",
        type="bridge",
        context={"title": ["Title"], "sentences": [["Sentence one."]]},
    )
    workspace = prepare_hotpot_case(item, tmp_path, "agent")
    assert (workspace / "contexts.json").exists()
    assert workspace.name == "case_case-1"


def test_benchmark_runner_scores_fake_agent(tmp_path: Path):
    class FakeAgent:
        async def run(self, task):
            return AgentRunResult(
                run_id="run-1",
                final_message="FINAL_ANSWER: cat",
                tool_calls=[
                    {
                        "tool": "fs_read",
                        "args": {"path": "contexts.json"},
                        "observation": {"ok": True},
                    }
                ],
                events=[{"type": "run.completed"}],
            )

    item = BenchmarkItem(
        id="case-1",
        question="q",
        answer="a cat",
        level="hard",
        type="bridge",
        context={"title": ["Title"], "sentences": [["Sentence."]]},
    )
    benchmark = HotpotQABenchmark(
        agent_builder=lambda workspace: FakeAgent(),
        direct_agent_builder=lambda workspace: FakeAgent(),
        reports_dir=tmp_path / "reports",
    )

    import asyncio

    result = asyncio.run(benchmark.run_case(item, tmp_path / "cases", "agent"))
    assert result.em == 1.0
    assert result.f1 == 1.0
    assert result.context_file_read is True
    assert result.evidence_selected is False
    assert result.answer_format_valid is True
    assert result.completed is True
