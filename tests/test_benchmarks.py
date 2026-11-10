import asyncio

from pathlib import Path

from evo_harness.benchmarks import (
    BenchmarkItem,
    HotpotQABenchmark,
    SQuADBenchmark,
    exact_match,
    extract_final_answer,
    normalize_answer,
    prepare_hotpot_case,
    prepare_squad_case,
    token_f1,
)
from evo_harness.benchmarks import build_hotpot_naive_react_agent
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


def test_hotpot_naive_react_baseline_reads_context_without_selector(tmp_path: Path):
    class FakeReActAgent:
        async def run(self, task):
            return AgentRunResult(
                run_id="naive-react-run",
                final_message="FINAL_ANSWER: cat",
                tool_calls=[
                    {
                        "tool": "list_workspace",
                        "args": {"path": "."},
                        "observation": {"ok": True},
                    },
                    {
                        "tool": "fs_read",
                        "args": {"path": "contexts.json"},
                        "observation": {"ok": True},
                    },
                ],
                events=[{"type": "run.completed"}],
            )

    item = BenchmarkItem(
        id="naive-1",
        question="q",
        answer="cat",
        level="hard",
        type="bridge",
        context={"title": ["Title"], "sentences": [["Sentence."]]},
    )
    benchmark = HotpotQABenchmark(
        agent_builder=lambda workspace: FakeReActAgent(),
        naive_react_agent_builder=lambda workspace: FakeReActAgent(),
        reports_dir=tmp_path / "reports",
    )
    result = asyncio.run(
        benchmark.run_case(item, tmp_path / "cases", "naive_react")
    )
    assert result.em == 1.0
    assert result.context_file_read is True
    assert result.evidence_selected is False
    assert result.answer_format_valid is True


def test_naive_react_builder_has_no_specialized_evidence_tool(tmp_path: Path):
    agent = build_hotpot_naive_react_agent(tmp_path)
    assert "fs_read" in agent.registry.tools
    assert "list_workspace" in agent.registry.tools
    assert "select_evidence" not in agent.registry.tools


def test_squad_prepare_case_creates_isolated_evidence(tmp_path: Path):
    item = BenchmarkItem(
        id="squad-1",
        question="What color is the cat?",
        answer="black cat",
        level="Cat",
        type="reading-comprehension",
        context={"text": "The cat is black."},
    )
    workspace = prepare_squad_case(item, tmp_path, "agent")
    evidence = workspace / "evidence.md"
    assert evidence.exists()
    assert "The cat is black." in evidence.read_text(encoding="utf-8")


def test_squad_benchmark_scores_fake_agent(tmp_path: Path):
    class FakeAgent:
        async def run(self, task):
            return AgentRunResult(
                run_id="squad-run-1",
                final_message="FINAL_ANSWER: black cat",
                tool_calls=[
                    {
                        "tool": "fs_read",
                        "args": {"path": "evidence.md"},
                        "observation": {"ok": True},
                    }
                ],
                events=[{"type": "run.completed"}],
            )

    item = BenchmarkItem(
        id="squad-1",
        question="What color is the cat?",
        answer="black cat",
        level="Cat",
        type="reading-comprehension",
        context={"text": "The cat is black."},
    )
    benchmark = SQuADBenchmark(
        agent_builder=lambda workspace: FakeAgent(),
        direct_agent_builder=lambda workspace: FakeAgent(),
        reports_dir=tmp_path / "reports",
    )

    import asyncio

    result = asyncio.run(benchmark.run_case(item, tmp_path / "cases", "agent"))
    assert result.em == 1.0
    assert result.f1 == 1.0
    assert result.context_file_read is True
    assert result.answer_format_valid is True
