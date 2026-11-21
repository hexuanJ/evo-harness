from __future__ import annotations

import json
import math
import random
import re
import string
import time
import uuid
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

import duckdb

from .events import JsonlEventStore
from .loop import AgentLoop
from .model import OpenAICompatibleModel
from .policy import Policy
from .tools import Tool, ToolRegistry, fs_read, list_workspace, select_evidence


HOTPOT_SYSTEM_PROMPT = """You are EvoHarness in a deterministic HotpotQA evaluation.

Rules:
1. Use only evidence supplied by the benchmark workspace.
2. Do not use external web pages.
3. Use select_evidence first to choose relevant passages from contexts.json.
4. Prefer short, exact entity, number, or yes/no answers.
5. Do not paraphrase or shorten a noun phrase unless necessary.
6. Do not output explanations unless explicitly requested.
7. The final line must be exactly:
FINAL_ANSWER: <short answer>
"""

HOTPOT_REACT_SYSTEM_PROMPT = """You are a minimal ReAct baseline.

Rules:
1. Think, then call a local tool, then observe.
2. Use only files in the isolated workspace; do not use the web.
3. You may choose which file to read and when to stop.
4. Prefer short, exact entity, number, or yes/no answers.
5. The final line must be exactly:
FINAL_ANSWER: <short answer>
"""


@dataclass
class BenchmarkItem:
    id: str
    question: str
    answer: str
    level: str
    type: str
    context: dict[str, Any] | None = None


@dataclass
class BenchmarkResult:
    item_id: str
    level: str
    question_type: str
    question: str
    gold_answer: str
    predicted_answer: str
    raw_answer: str
    em: float
    f1: float
    correct: bool
    completed: bool
    max_steps_reached: bool
    run_error: bool
    duration_seconds: float
    tool_calls: int
    tool_errors: int
    context_file_read: bool
    evidence_selected: bool
    answer_format_valid: bool
    run_id: str
    trace_path: str | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class BenchmarkReport:
    benchmark_id: str
    benchmark: str
    mode: str
    model: str
    dataset_path: str
    started_at: float
    limit: int | None
    offset: int
    level: str | None
    max_steps: int
    summary: dict[str, Any] = field(default_factory=dict)
    results: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_hotpotqa_items(
    dataset_path: Path,
    limit: int | None = 5,
    offset: int = 0,
    level: str | None = None,
    question_type: str | None = None,
    balanced: bool = False,
) -> list[BenchmarkItem]:
    """Load deterministic HotpotQA rows from the official parquet export."""

    if not dataset_path.exists():
        raise FileNotFoundError(f"benchmark dataset not found: {dataset_path}")

    con = duckdb.connect()
    table = f"read_parquet('{dataset_path}')"
    clauses: list[str] = []
    params: list[Any] = []

    if level:
        clauses.append("level = ?")
        params.append(level)
    if question_type:
        clauses.append("type = ?")
        params.append(question_type)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    if balanced:
        sql = f"""
        WITH ranked AS (
          SELECT id, question, answer, level, type, context,
                 row_number() OVER (PARTITION BY level ORDER BY id) AS rn
          FROM {table}
          {where}
        )
        SELECT id, question, answer, level, type, context
        FROM ranked
        WHERE rn <= ?
        ORDER BY level, id
        """
        rows = con.execute(sql, [*params, limit]).fetchall()
    else:
        sql = f"""
        SELECT id, question, answer, level, type, context
        FROM {table}
        {where}
        ORDER BY id
        LIMIT ? OFFSET ?
        """
        rows = con.execute(sql, [*params, limit, offset]).fetchall()

    return [
        BenchmarkItem(
            id=row[0],
            question=row[1],
            answer=row[2],
            level=row[3],
            type=row[4],
            context=row[5],
        )
        for row in rows
    ]


def prepare_hotpot_case(
    item: BenchmarkItem,
    benchmark_root: Path,
    mode: str,
) -> Path:
    """Create one isolated workspace per question to avoid cross-sample leakage."""

    safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", item.id)
    workspace = benchmark_root / f"case_{safe_id}"
    workspace.mkdir(parents=True, exist_ok=True)

    if mode in {"agent", "naive_react"}:
        contexts: list[dict[str, str]] = []
        raw_context = item.context or {}
        titles = raw_context.get("title", [])
        sentences = raw_context.get("sentences", [])
        for title, sentence_list in zip(titles, sentences):
            contexts.append(
                {
                    "title": title,
                    "text": "".join(sentence_list).strip(),
                }
            )
        payload = {
            "dataset": "HotpotQA Distractor validation",
            "question_id": item.id,
            "candidate_contexts": contexts,
        }
        (workspace / "contexts.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    # Remove outputs from previous runs of the same deterministic case.
    output = workspace / "output"
    if output.exists():
        for path in output.glob("**/*"):
            if path.is_file():
                path.unlink()

    return workspace


def extract_final_answer(raw_answer: str) -> str:
    """Extract the benchmark answer while preserving a useful raw transcript."""

    matches = re.findall(r"FINAL_ANSWER\s*:\s*(.+)", raw_answer, flags=re.IGNORECASE)
    if matches:
        answer = matches[-1].strip()
    else:
        lines = [line.strip() for line in raw_answer.splitlines() if line.strip()]
        answer = lines[-1] if lines else ""

    answer = answer.strip().strip('"').strip("'")
    answer = re.sub(r"^\**\s*", "", answer)
    answer = re.sub(r"\s*\**$", "", answer)
    return answer


def normalize_answer(value: str) -> list[str]:
    """HotpotQA-style normalization for EM and token-F1."""

    text = value.lower()
    text = "".join(ch for ch in text if ch not in set(string.punctuation))
    text = re.sub(r"\b(a|an|the)\b", " ", text)
    return text.split()


def exact_match(predicted: str, gold: str) -> float:
    return float(normalize_answer(predicted) == normalize_answer(gold))


def token_f1(predicted: str, gold: str) -> float:
    prediction_tokens = normalize_answer(predicted)
    gold_tokens = normalize_answer(gold)
    common = Counter(prediction_tokens) & Counter(gold_tokens)
    num_same = sum(common.values())
    if not prediction_tokens or not gold_tokens:
        return float(prediction_tokens == gold_tokens)
    if num_same == 0:
        return 0.0

    precision = num_same / len(prediction_tokens)
    recall = num_same / len(gold_tokens)
    return 2 * precision * recall / (precision + recall)


def build_hotpot_agent(workspace: Path, max_steps: int = 6) -> AgentLoop:
    policy = Policy(
        workspace_root=workspace,
        http_allow_domains=set(),
        max_steps=max_steps,
        allow_output_write=False,
        allow_general_write=False,
    )
    registry = ToolRegistry()
    registry.register(
        Tool(
            name="fs_read",
            description="Read a benchmark evidence file in the isolated workspace.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
            handler=fs_read,
        )
    )
    registry.register(
        Tool(
            name="list_workspace",
            description="List files in the isolated benchmark workspace.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
            },
            handler=list_workspace,
        )
    )
    registry.register(
        Tool(
            name="select_evidence",
            description="Select relevant passages from contexts.json before reasoning.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "query": {"type": "string"},
                    "top_k": {"type": "integer", "minimum": 1, "maximum": 10},
                },
                "required": ["path", "query"],
            },
            handler=select_evidence,
        )
    )
    return AgentLoop(
        model=OpenAICompatibleModel(temperature=0.0),
        registry=registry,
        policy=policy,
        event_store=JsonlEventStore(Path(".evo/runs")),
        system_prompt=HOTPOT_SYSTEM_PROMPT,
    )


def build_hotpot_direct_agent(max_steps: int = 6) -> Callable[[Path], AgentLoop]:
    """Build a no-tool baseline to isolate the value of harness evidence access."""

    def build(workspace: Path) -> AgentLoop:
        policy = Policy(
            workspace_root=workspace,
            http_allow_domains=set(),
            max_steps=max_steps,
            allow_output_write=False,
            allow_general_write=False,
        )
        return AgentLoop(
            model=OpenAICompatibleModel(temperature=0.0),
            registry=ToolRegistry(),
            policy=policy,
            event_store=JsonlEventStore(Path(".evo/runs")),
            system_prompt=HOTPOT_SYSTEM_PROMPT,
        )

    return build


def build_hotpot_naive_react_agent(
    workspace: Path,
    max_steps: int = 6,
) -> AgentLoop:
    """Minimal ReAct baseline: same evidence, no specialized evidence selector."""

    policy = Policy(
        workspace_root=workspace,
        http_allow_domains=set(),
        max_steps=max_steps,
        allow_output_write=False,
        allow_general_write=False,
    )
    registry = ToolRegistry()
    registry.register(
        Tool(
            name="fs_read",
            description="Read a local evidence file.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
            handler=fs_read,
        )
    )
    registry.register(
        Tool(
            name="list_workspace",
            description="List files in the isolated workspace.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
            },
            handler=list_workspace,
        )
    )
    return AgentLoop(
        model=OpenAICompatibleModel(temperature=0.0),
        registry=registry,
        policy=policy,
        event_store=JsonlEventStore(Path(".evo/runs")),
        system_prompt=HOTPOT_REACT_SYSTEM_PROMPT,
    )


class HotpotQABenchmark:
    """Run the public HotpotQA Distractor validation subset."""

    def __init__(
        self,
        agent_builder: Callable[[Path], AgentLoop],
        direct_agent_builder: Callable[[Path], AgentLoop] | None = None,
        naive_react_agent_builder: Callable[[Path], AgentLoop] | None = None,
        reports_dir: Path = Path(".evo/benchmarks/hotpotqa"),
        max_steps: int = 6,
    ):
        self.agent_builder = agent_builder
        self.direct_agent_builder = direct_agent_builder or agent_builder
        self.naive_react_agent_builder = (
            naive_react_agent_builder or agent_builder
        )
        self.reports_dir = Path(reports_dir)
        self.max_steps = max_steps

    def _task(self, item: BenchmarkItem, mode: str, workspace: Path) -> str:
        if mode == "agent":
            return (
                "Call select_evidence on contexts.json with the full question as query. "
                "It contains candidate passages and possibly distractors. "
                "Use only the selected relevant passages, resolve multi-hop reasoning, "
                "and answer the question.\n\n"
                f"Question: {item.question}\n\n"
                "Give the final line as: FINAL_ANSWER: <short answer>"
            )

        if mode == "naive_react":
            return (
                "Inspect local files with tools when useful, reason over the "
                "evidence you read, and answer the question.\n\n"
                f"Question: {item.question}\n\n"
                "Give the final line as: FINAL_ANSWER: <short answer>"
            )

        return (
            "Answer the question directly. If uncertain, provide your best short answer.\n\n"
            f"Question: {item.question}\n\n"
            "Give the final line as: FINAL_ANSWER: <short answer>"
        )

    def _evaluate_result(
        self,
        item: BenchmarkItem,
        mode: str,
        result,
        duration: float,
        error: str | None = None,
    ) -> BenchmarkResult:
        raw_answer = result.final_message if result is not None else ""
        predicted = extract_final_answer(raw_answer)
        tool_calls = result.tool_calls if result is not None else []
        event_types = {event.get("type", "") for event in (result.events if result else [])}
        em = exact_match(predicted, item.answer)
        answer_format_valid = bool(
            re.search(r"FINAL_ANSWER\s*:", raw_answer, flags=re.IGNORECASE)
        )

        return BenchmarkResult(
            item_id=item.id,
            level=item.level,
            question_type=item.type,
            question=item.question,
            gold_answer=item.answer,
            predicted_answer=predicted,
            raw_answer=raw_answer,
            em=em,
            f1=token_f1(predicted, item.answer),
            correct=em == 1.0,
            completed="run.completed" in event_types,
            max_steps_reached="run.stopped.max_steps" in event_types,
            run_error=error is not None,
            duration_seconds=round(duration, 6),
            tool_calls=len(tool_calls),
            tool_errors=sum(
                1 for call in tool_calls if call.get("observation", {}).get("ok") is False
            ),
            context_file_read=mode in {"agent", "naive_react"}
            and any(
                call.get("tool") == "fs_read"
                and call.get("observation", {}).get("ok") is True
                and Path(str(call.get("args", {}).get("path", ""))).name == "contexts.json"
                for call in tool_calls
            ),
            evidence_selected=mode == "agent"
            and any(
                call.get("tool") == "select_evidence"
                and call.get("observation", {}).get("ok") is True
                and Path(str(call.get("args", {}).get("path", ""))).name == "contexts.json"
                for call in tool_calls
            ),
            answer_format_valid=answer_format_valid,
            run_id=result.run_id if result is not None else "",
            trace_path=f".evo/runs/{result.run_id}.jsonl" if result is not None else None,
            error=error,
        )

    async def run_case(
        self,
        item: BenchmarkItem,
        benchmark_root: Path,
        mode: str = "agent",
    ) -> BenchmarkResult:
        started = time.time()
        if mode not in {"agent", "direct", "naive_react"}:
            raise ValueError("mode must be 'agent', 'direct', or 'naive_react'")

        workspace = prepare_hotpot_case(item, benchmark_root, mode)
        builder = (
            self.direct_agent_builder
            if mode == "direct"
            else (
                self.naive_react_agent_builder
                if mode == "naive_react"
                else self.agent_builder
            )
        )
        agent = builder(workspace)
        task = self._task(item, mode, workspace)
        result = None
        error = None

        try:
            result = await agent.run(task)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"

        return self._evaluate_result(
            item,
            mode,
            result,
            time.time() - started,
            error,
        )

    async def run(
        self,
        dataset_path: Path,
        benchmark_root: Path,
        mode: str = "agent",
        limit: int | None = 5,
        offset: int = 0,
        level: str | None = None,
        question_type: str | None = None,
        balanced: bool = False,
    ) -> BenchmarkReport:
        items = load_hotpotqa_items(
            dataset_path,
            limit=limit,
            offset=offset,
            level=level,
            question_type=question_type,
            balanced=balanced,
        )
        results: list[BenchmarkResult] = []
        for item in items:
            results.append(await self.run_case(item, benchmark_root, mode))

        total = len(results)
        em_sum = sum(result.em for result in results)
        f1_sum = sum(result.f1 for result in results)
        completed = sum(1 for result in results if result.completed and not result.run_error)
        context_reads = sum(1 for result in results if result.context_file_read)
        selected = sum(1 for result in results if result.evidence_selected)
        valid_formats = sum(1 for result in results if result.answer_format_valid)
        tool_errors = sum(result.tool_errors for result in results)
        duration = sum(result.duration_seconds for result in results)

        by_level: dict[str, dict[str, float | int]] = {}
        for current_level in sorted({result.level for result in results}):
            subset = [result for result in results if result.level == current_level]
            by_level[current_level] = {
                "count": len(subset),
                "em": sum(result.em for result in subset) / len(subset),
                "f1": sum(result.f1 for result in subset) / len(subset),
            }

        report = BenchmarkReport(
            benchmark_id=uuid.uuid4().hex,
            benchmark="hotpotqa-distractor-validation",
            mode=mode,
            model=OpenAICompatibleModel().model,
            dataset_path=str(dataset_path),
            started_at=time.time(),
            limit=limit,
            offset=offset,
            level=level,
            max_steps=self.max_steps,
            results=[result.to_dict() for result in results],
            summary={
                "count": total,
                "em": em_sum / total if total else 0.0,
                "f1": f1_sum / total if total else 0.0,
                "completed_rate": completed / total if total else 0.0,
                "context_read_rate": context_reads / total if total else 0.0,
                "evidence_select_rate": selected / total if total else 0.0,
                "answer_format_rate": valid_formats / total if total else 0.0,
                "tool_errors": tool_errors,
                "error_count": sum(1 for result in results if result.run_error),
                "max_steps_count": sum(
                    1 for result in results if result.max_steps_reached
                ),
                "total_duration_seconds": round(duration, 6),
                "average_duration_seconds": round(duration / total, 6) if total else 0.0,
                "by_level": by_level,
            },
        )
        self._save_report(report)
        return report

    def _save_report(self, report: BenchmarkReport) -> None:
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        path = self.reports_dir / f"{report.benchmark_id}.json"
        path.write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )
        (self.reports_dir / f"{report.benchmark_id}.md").write_text(
            render_benchmark_markdown(report),
            encoding="utf-8",
        )


SQUAD_SYSTEM_PROMPT = """You are EvoHarness in a deterministic SQuAD evaluation.

Rules:
1. Use only the supplied evidence passage.
2. Do not use external web pages.
3. Return the shortest exact span that answers the question.
4. Do not output explanations.
5. The final line must be exactly:
FINAL_ANSWER: <short answer>
"""


def load_squad_items(
    dataset_path: Path,
    limit: int | None = 5,
    offset: int = 0,
    order: str = "hash",
) -> list[BenchmarkItem]:
    """Load deterministic SQuAD validation rows from the parquet export."""

    if not dataset_path.exists():
        raise FileNotFoundError(f"benchmark dataset not found: {dataset_path}")

    if order not in {"id", "hash"}:
        raise ValueError("order must be 'id' or 'hash'")
    order_sql = "ORDER BY md5(id)" if order == "hash" else "ORDER BY id"

    con = duckdb.connect()
    rows = con.execute(
        f"""
        SELECT id, title, context, question, answers
        FROM read_parquet('{dataset_path}')
        {order_sql}
        LIMIT ? OFFSET ?
        """,
        [limit, offset],
    ).fetchall()

    return [
        BenchmarkItem(
            id=row[0],
            question=row[3],
            answer=row[4]["text"][0] if row[4]["text"] else "",
            level=row[1],
            type="reading-comprehension",
            context={"text": row[2]},
        )
        for row in rows
    ]


def prepare_squad_case(
    item: BenchmarkItem,
    benchmark_root: Path,
    mode: str,
) -> Path:
    safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", item.id)
    workspace = benchmark_root / f"case_{safe_id}"
    workspace.mkdir(parents=True, exist_ok=True)

    if mode == "agent":
        context = str((item.context or {}).get("text", ""))
        (workspace / "evidence.md").write_text(
            f"# {item.level}\n\n{context}\n",
            encoding="utf-8",
        )

    output = workspace / "output"
    if output.exists():
        for path in output.glob("**/*"):
            if path.is_file():
                path.unlink()

    return workspace


def build_squad_agent(workspace: Path, max_steps: int = 4) -> AgentLoop:
    policy = Policy(
        workspace_root=workspace,
        http_allow_domains=set(),
        max_steps=max_steps,
        allow_output_write=False,
        allow_general_write=False,
    )
    registry = ToolRegistry()
    registry.register(
        Tool(
            name="fs_read",
            description="Read the SQuAD evidence passage.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
            handler=fs_read,
        )
    )
    registry.register(
        Tool(
            name="list_workspace",
            description="List files in the isolated benchmark workspace.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string"}},
            },
            handler=list_workspace,
        )
    )
    return AgentLoop(
        model=OpenAICompatibleModel(temperature=0.0),
        registry=registry,
        policy=policy,
        event_store=JsonlEventStore(Path(".evo/runs")),
        system_prompt=SQUAD_SYSTEM_PROMPT,
    )


def build_squad_direct_agent(max_steps: int = 4) -> Callable[[Path], AgentLoop]:
    def build(workspace: Path) -> AgentLoop:
        policy = Policy(
            workspace_root=workspace,
            http_allow_domains=set(),
            max_steps=max_steps,
            allow_output_write=False,
            allow_general_write=False,
        )
        return AgentLoop(
            model=OpenAICompatibleModel(temperature=0.0),
            registry=ToolRegistry(),
            policy=policy,
            event_store=JsonlEventStore(Path(".evo/runs")),
            system_prompt=SQUAD_SYSTEM_PROMPT,
        )

    return build


class SQuADBenchmark:
    """Run the public SQuAD validation subset in direct/agent modes."""

    def __init__(
        self,
        agent_builder: Callable[[Path], AgentLoop],
        direct_agent_builder: Callable[[Path], AgentLoop] | None = None,
        reports_dir: Path = Path(".evo/benchmarks/squad"),
        max_steps: int = 4,
    ):
        self.agent_builder = agent_builder
        self.direct_agent_builder = direct_agent_builder or agent_builder
        self.reports_dir = Path(reports_dir)
        self.max_steps = max_steps

    def _task(self, item: BenchmarkItem, mode: str) -> str:
        if mode == "agent":
            return (
                "Read evidence.md with fs_read. Use only that passage to answer.\n\n"
                f"Question: {item.question}\n\n"
                "Give the final line as: FINAL_ANSWER: <short answer>"
            )
        return (
            f"Question: {item.question}\n\n"
            "Give the final line as: FINAL_ANSWER: <short answer>"
        )

    def _evaluate(
        self,
        item: BenchmarkItem,
        mode: str,
        result,
        duration: float,
        error: str | None = None,
    ) -> BenchmarkResult:
        raw_answer = result.final_message if result is not None else ""
        predicted = extract_final_answer(raw_answer)
        tool_calls = result.tool_calls if result is not None else []
        event_types = {
            event.get("type", "") for event in (result.events if result else [])
        }
        em = exact_match(predicted, item.answer)
        return BenchmarkResult(
            item_id=item.id,
            level=item.level,
            question_type=item.type,
            question=item.question,
            gold_answer=item.answer,
            predicted_answer=predicted,
            raw_answer=raw_answer,
            em=em,
            f1=token_f1(predicted, item.answer),
            correct=em == 1.0,
            completed="run.completed" in event_types,
            max_steps_reached="run.stopped.max_steps" in event_types,
            run_error=error is not None,
            duration_seconds=round(duration, 6),
            tool_calls=len(tool_calls),
            tool_errors=sum(
                1
                for call in tool_calls
                if call.get("observation", {}).get("ok") is False
            ),
            context_file_read=mode == "agent"
            and any(
                call.get("tool") == "fs_read"
                and call.get("observation", {}).get("ok") is True
                and Path(str(call.get("args", {}).get("path", ""))).name
                == "evidence.md"
                for call in tool_calls
            ),
            evidence_selected=False,
            answer_format_valid=bool(
                re.search(r"FINAL_ANSWER\s*:", raw_answer, flags=re.IGNORECASE)
            ),
            run_id=result.run_id if result is not None else "",
            trace_path=f".evo/runs/{result.run_id}.jsonl"
            if result is not None
            else None,
            error=error,
        )

    async def run_case(
        self,
        item: BenchmarkItem,
        benchmark_root: Path,
        mode: str = "agent",
    ) -> BenchmarkResult:
        started = time.time()
        if mode not in {"agent", "direct"}:
            raise ValueError("mode must be 'agent' or 'direct'")

        workspace = prepare_squad_case(item, benchmark_root, mode)
        builder = self.direct_agent_builder if mode == "direct" else self.agent_builder
        result = None
        error = None
        try:
            result = await builder(workspace).run(self._task(item, mode))
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        return self._evaluate(item, mode, result, time.time() - started, error)

    async def run(
        self,
        dataset_path: Path,
        benchmark_root: Path,
        mode: str = "agent",
        limit: int | None = 30,
        offset: int = 0,
        order: str = "hash",
    ) -> BenchmarkReport:
        items = load_squad_items(
            dataset_path,
            limit=limit,
            offset=offset,
            order=order,
        )
        results = [
            await self.run_case(item, benchmark_root, mode) for item in items
        ]
        total = len(results)
        duration = sum(result.duration_seconds for result in results)
        by_title: dict[str, dict[str, float | int]] = {}
        for title in sorted({result.level for result in results}):
            subset = [result for result in results if result.level == title]
            by_title[title] = {
                "count": len(subset),
                "em": sum(result.em for result in subset) / len(subset),
                "f1": sum(result.f1 for result in subset) / len(subset),
            }

        report = BenchmarkReport(
            benchmark_id=uuid.uuid4().hex,
            benchmark="squad-validation",
            mode=mode,
            model=OpenAICompatibleModel().model,
            dataset_path=str(dataset_path),
            started_at=time.time(),
            limit=limit,
            offset=offset,
            level=order,
            max_steps=self.max_steps,
            results=[result.to_dict() for result in results],
            summary={
                "count": total,
                "em": sum(result.em for result in results) / total if total else 0.0,
                "f1": sum(result.f1 for result in results) / total if total else 0.0,
                "completed_rate": (
                    sum(
                        1
                        for result in results
                        if result.completed and not result.run_error
                    )
                    / total
                    if total
                    else 0.0
                ),
                "context_read_rate": (
                    sum(1 for result in results if result.context_file_read) / total
                    if total
                    else 0.0
                ),
                "answer_format_rate": (
                    sum(1 for result in results if result.answer_format_valid) / total
                    if total
                    else 0.0
                ),
                "tool_errors": sum(result.tool_errors for result in results),
                "error_count": sum(1 for result in results if result.run_error),
                "max_steps_count": sum(
                    1 for result in results if result.max_steps_reached
                ),
                "total_duration_seconds": round(duration, 6),
                "average_duration_seconds": round(duration / total, 6) if total else 0.0,
                "by_title": by_title,
            },
        )
        self._save_report(report)
        return report

    def _save_report(self, report: BenchmarkReport) -> None:
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        path = self.reports_dir / f"{report.benchmark_id}.json"
        path.write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2, default=str)
            + "\n",
            encoding="utf-8",
        )
        (self.reports_dir / f"{report.benchmark_id}.md").write_text(
            render_benchmark_markdown(report),
            encoding="utf-8",
        )


def load_benchmark_report(
    reports_dir: Path,
    identifier: str,
) -> tuple[dict[str, Any], Path] | None:
    root = Path(reports_dir)
    if not root.exists():
        return None

    for path in sorted(root.rglob("*.json")):
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if report.get("benchmark_id") == identifier:
            return report, path
    return None


def compare_benchmark_reports(
    baseline: dict[str, Any],
    treatment: dict[str, Any],
) -> dict[str, Any]:
    base_summary = baseline.get("summary", {})
    treat_summary = treatment.get("summary", {})
    base_results = baseline.get("results", [])
    treat_results = treatment.get("results", [])
    base_by_id = {row.get("item_id"): row for row in base_results if row.get("item_id")}
    treat_by_id = {
        row.get("item_id"): row for row in treat_results if row.get("item_id")
    }
    paired_ids = sorted(set(base_by_id).intersection(treat_by_id))
    paired_stats = paired_benchmark_stats(
        [base_by_id[item_id] for item_id in paired_ids],
        [treat_by_id[item_id] for item_id in paired_ids],
    )
    comparison = {
        "baseline": {
            "benchmark_id": baseline.get("benchmark_id"),
            "mode": baseline.get("mode"),
            "model": baseline.get("model"),
            "em": base_summary.get("em", 0),
            "f1": base_summary.get("f1", 0),
            "count": base_summary.get("count", 0),
        },
        "treatment": {
            "benchmark_id": treatment.get("benchmark_id"),
            "mode": treatment.get("mode"),
            "model": treatment.get("model"),
            "em": treat_summary.get("em", 0),
            "f1": treat_summary.get("f1", 0),
            "count": treat_summary.get("count", 0),
        },
        "delta": {
            "em": treat_summary.get("em", 0) - base_summary.get("em", 0),
            "f1": treat_summary.get("f1", 0) - base_summary.get("f1", 0),
        },
    }
    comparison["paired_validity"] = paired_stats
    comparison["reliability_delta"] = {
        key: treat_summary.get(key, 0) - base_summary.get(key, 0)
        for key in (
            "completed_rate",
            "context_read_rate",
            "evidence_select_rate",
            "answer_format_rate",
        )
        if key in base_summary or key in treat_summary
    }
    comparison["reliability_delta"]["tool_errors"] = (
        treat_summary.get("tool_errors", 0) - base_summary.get("tool_errors", 0)
    )
    comparison["reliability_delta"]["run_errors"] = (
        treat_summary.get("error_count", 0) - base_summary.get("error_count", 0)
    )
    return comparison


def _exact_two_sided_binomial(successes: int, trials: int, probability: float = 0.5) -> float:
    """Two-sided exact sign-test p-value without requiring scipy."""

    if trials <= 0:
        return 1.0
    successes = max(0, min(trials, successes))
    tail_probability = 0.0
    if successes <= trials / 2:
        for value in range(successes + 1):
            tail_probability += (
                math.comb(trials, value)
                * probability**value
                * (1 - probability) ** (trials - value)
            )
    else:
        for value in range(successes, trials + 1):
            tail_probability += (
                math.comb(trials, value)
                * probability**value
                * (1 - probability) ** (trials - value)
            )
    return min(1.0, tail_probability * 2)


def paired_benchmark_stats(
    baseline_results: list[dict[str, Any]],
    treatment_results: list[dict[str, Any]],
    *,
    seed: int = 42,
    bootstrap_samples: int = 10_000,
) -> dict[str, Any]:
    """Compute paired lift validity for same-item baseline/treatment results."""

    if len(baseline_results) != len(treatment_results):
        return {
            "valid": False,
            "reason": "baseline and treatment result counts differ",
            "paired_sample_count": 0,
        }
    count = len(baseline_results)
    if count == 0:
        return {
            "valid": False,
            "reason": "no paired samples",
            "paired_sample_count": 0,
        }

    treatment_only_correct = sum(
        1
        for base, treat in zip(baseline_results, treatment_results)
        if not base.get("em") and treat.get("em")
    )
    baseline_only_correct = sum(
        1
        for base, treat in zip(baseline_results, treatment_results)
        if base.get("em") and not treat.get("em")
    )
    f1_deltas = [
        treat.get("f1", 0) - base.get("f1", 0)
        for base, treat in zip(baseline_results, treatment_results)
    ]
    em_deltas = [
        int(bool(treat.get("em"))) - int(bool(base.get("em")))
        for base, treat in zip(baseline_results, treatment_results)
    ]
    generator = random.Random(seed)
    bootstrap_f1_deltas: list[float] = []
    for _ in range(bootstrap_samples):
        sample = [
            f1_deltas[generator.randrange(count)] for _ in range(count)
        ]
        bootstrap_f1_deltas.append(sum(sample) / count)
    bootstrap_f1_deltas.sort()
    low_index = max(0, int(0.025 * bootstrap_samples))
    high_index = min(bootstrap_samples - 1, int(0.975 * bootstrap_samples))
    return {
        "valid": True,
        "paired_sample_count": count,
        "em_only_treatment": treatment_only_correct,
        "em_only_baseline": baseline_only_correct,
        "mcnemar_sign_test_p_em": _exact_two_sided_binomial(
            max(treatment_only_correct, baseline_only_correct),
            treatment_only_correct + baseline_only_correct,
        ),
        "em_delta_paired": sum(em_deltas) / count,
        "f1_delta_paired": sum(f1_deltas) / count,
        "f1_delta_bootstrap_ci95": [
            bootstrap_f1_deltas[low_index],
            bootstrap_f1_deltas[high_index],
        ],
        "bootstrap_samples": bootstrap_samples,
        "bootstrap_seed": seed,
        "f1_significance": (
            "bootstrap_ci_excludes_zero"
            if bootstrap_f1_deltas[low_index] > 0
            or bootstrap_f1_deltas[high_index] < 0
            else "not_significant_at_95"
        ),
    }


def render_benchmark_markdown(report: BenchmarkReport | dict[str, Any]) -> str:
    data = report.to_dict() if isinstance(report, BenchmarkReport) else report
    summary = data.get("summary", {})
    lines = [
        f"# {str(data.get('benchmark', 'agent-benchmark')).upper()} Benchmark {data.get('benchmark_id', '')}",
        "",
        f"- Mode: `{data.get('mode')}`",
        f"- Model: `{data.get('model')}`",
        f"- Count: {summary.get('count', 0)}",
        f"- EM: `{summary.get('em', 0):.4f}`",
        f"- F1: `{summary.get('f1', 0):.4f}`",
        f"- Completion: `{summary.get('completed_rate', 0):.4f}`",
        f"- Context read: `{summary.get('context_read_rate', 0):.4f}`",
        f"- Evidence selected: `{summary.get('evidence_select_rate', 0):.4f}`",
        f"- Valid answer format: `{summary.get('answer_format_rate', 0):.4f}`",
        f"- Errors: `{summary.get('error_count', 0)}`",
        f"- Max-step failures: `{summary.get('max_steps_count', 0)}`",
        "",
        "## Per-level",
        "",
        "| Level | Count | EM | F1 |",
        "|---|---:|---:|---:|",
    ]
    for level, values in summary.get("by_level", {}).items():
        lines.append(
            f"| {level} | {values.get('count', 0)} | "
            f"{values.get('em', 0):.4f} | {values.get('f1', 0):.4f} |"
        )

    if summary.get("by_title"):
        lines.extend(
            [
                "",
                "## Per-title",
                "",
                "| Title | Count | EM | F1 |",
                "|---|---:|---:|---:|",
            ]
        )
        for title, values in summary.get("by_title", {}).items():
            safe_title = str(title).replace("|", "\\|")
            lines.append(
                f"| {safe_title} | {values.get('count', 0)} | "
                f"{values.get('em', 0):.4f} | {values.get('f1', 0):.4f} |"
            )

    lines.extend(
        [
            "",
            "## Cases",
            "",
            "| ID | Level | Gold | Predicted | EM | F1 | Evidence Read |",
            "|---|---|---|---|---:|---:|---|",
        ]
    )
    for result in data.get("results", []):
        gold = str(result.get("gold_answer", "")).replace("|", "\\|")
        predicted = str(result.get("predicted_answer", "")).replace("|", "\\|")
        lines.append(
            f"| `{result.get('item_id')}` | {result.get('level')} | {gold} | {predicted} | "
            f"{result.get('em', 0):.0f} | {result.get('f1', 0):.3f} | "
            f"{'yes' if result.get('context_file_read') else 'no'} |"
        )

    return "\n".join(lines) + "\n"
