"""Retrieval benchmark for the education RAG plane."""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .rag import BM25RagSearch, EducationalRagRetriever, RagIndex


@dataclass
class RagEvalCase:
    case_id: str
    query: str
    expected_chunk_ids: list[str] = field(default_factory=list)
    required_terms: list[str] = field(default_factory=list)
    query_type: str = "base"


@dataclass
class RagEvalResult:
    case_id: str
    query: str
    query_type: str
    top_k: int
    expected_chunk_ids: list[str]
    retrieved_chunk_ids: list[str]
    chunk_recall: float
    term_recall: float
    exact_top1: float
    reciprocal_rank: float
    citation_metadata_valid: bool
    passed: bool
    duration_seconds: float
    missing_chunks: list[str] = field(default_factory=list)
    missing_terms: list[str] = field(default_factory=list)
    chunk_recall_at_k: dict[str, float] = field(default_factory=dict)
    term_recall_at_k: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RagEvalReport:
    report_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: float = field(default_factory=time.time)
    index_id: str = ""
    retriever: str = "bm25"
    top_k: int = 5
    min_chunk_recall: float = 0.80
    min_term_recall: float = 0.80
    summary: dict[str, float | int] = field(default_factory=dict)
    results: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_rag_eval_cases(path: str | Path) -> list[RagEvalCase]:
    raw_text = Path(path).read_text(encoding="utf-8")
    if raw_text.lstrip().startswith("["):
        rows = json.loads(raw_text)
    else:
        rows = [json.loads(line) for line in raw_text.splitlines() if line.strip()]
    cases: list[RagEvalCase] = []
    for row in rows:
        case_id = str(row.get("case_id", "")).strip()
        query = str(row.get("query", "")).strip()
        if not case_id or not query:
            raise ValueError("each rag eval case requires case_id and query")
        cases.append(
            RagEvalCase(
                case_id=case_id,
                query=query,
                expected_chunk_ids=[
                    str(item) for item in row.get("expected_chunk_ids", [])
                ],
                required_terms=[
                    str(item) for item in row.get("required_terms", [])
                ],
                query_type=str(row.get("query_type", "base")),
            )
        )
    if not cases:
        raise ValueError(f"no rag eval cases found: {path}")
    return cases


def _term_recall(
    required_terms: list[str],
    results: list[dict[str, Any]],
) -> tuple[float, list[str]]:
    if not required_terms:
        return 1.0, []
    missing: list[str] = []
    for term in required_terms:
        normalized = term.lower()
        found = any(
            normalized in str(result.get("content", "")).lower()
            or normalized in str(result.get("title", "")).lower()
            for result in results
        )
        if not found:
            missing.append(term)
    return (len(required_terms) - len(missing)) / len(required_terms), missing


def _citation_metadata_valid(results: list[dict[str, Any]]) -> bool:
    required_keys = {
        "source_path",
        "source_sha256",
        "content_sha256",
        "heading_path",
        "start_line",
        "end_line",
    }
    return bool(results) and all(required_keys.issubset(result) for result in results)


def _recall_by_k(
    *,
    expected: list[str],
    retrieved: list[str],
    required_terms: list[str],
    results: list[dict[str, Any]],
    top_k: int,
) -> tuple[dict[str, float], dict[str, float]]:
    chunk_at_k: dict[str, float] = {}
    term_at_k: dict[str, float] = {}
    for k in sorted({1, 3, 5, top_k}):
        prefix_results = results[:k]
        prefix_ids = retrieved[:k]
        found = [item for item in expected if item in prefix_ids]
        term_recall, _missing = _term_recall(required_terms, prefix_results)
        chunk_at_k[str(k)] = (
            round(len(found) / len(expected), 6) if expected else 1.0
        )
        term_at_k[str(k)] = round(term_recall, 6)
    return chunk_at_k, term_at_k


def evaluate_retrieval_results(
    case: RagEvalCase,
    results: list[dict[str, Any]],
    *,
    top_k: int,
    min_chunk_recall: float,
    min_term_recall: float,
) -> RagEvalResult:
    started = time.monotonic()
    retrieved = [str(result.get("chunk_id", "")) for result in results]
    top_results = results[:top_k]
    expected = list(dict.fromkeys(case.expected_chunk_ids))
    found = [item for item in expected if item in retrieved[:top_k]]
    chunk_recall = len(found) / len(expected) if expected else 1.0
    term_recall, missing_terms = _term_recall(case.required_terms, top_results)
    chunk_at_k, term_at_k = _recall_by_k(
        expected=expected,
        retrieved=retrieved,
        required_terms=case.required_terms,
        results=results,
        top_k=top_k,
    )
    exact_top1 = (
        1.0
        if expected and retrieved and retrieved[0] in expected
        else 0.0
    )
    reciprocal_rank = 0.0
    for rank, chunk_id in enumerate(retrieved[:top_k], start=1):
        if chunk_id in expected:
            reciprocal_rank = 1.0 / rank
            break
    missing_chunks = [item for item in expected if item not in retrieved[:top_k]]
    passed = (
        chunk_recall >= min_chunk_recall
        and term_recall >= min_term_recall
        and _citation_metadata_valid(top_results)
    )
    return RagEvalResult(
        case_id=case.case_id,
        query=case.query,
        query_type=case.query_type,
        top_k=top_k,
        expected_chunk_ids=expected,
        retrieved_chunk_ids=retrieved[:top_k],
        chunk_recall=round(chunk_recall, 6),
        term_recall=round(term_recall, 6),
        exact_top1=exact_top1,
        reciprocal_rank=round(reciprocal_rank, 6),
        citation_metadata_valid=_citation_metadata_valid(top_results),
        passed=passed,
        duration_seconds=round(time.monotonic() - started, 6),
        missing_chunks=missing_chunks,
        missing_terms=missing_terms,
        chunk_recall_at_k=chunk_at_k,
        term_recall_at_k=term_at_k,
    )


def evaluate_rag_case(
    case: RagEvalCase,
    retriever: EducationalRagRetriever,
    *,
    top_k: int,
    min_chunk_recall: float,
    min_term_recall: float,
) -> RagEvalResult:
    results, _diagnostics = retriever.retrieve(
        case.query,
        top_k=top_k,
        required_terms=case.required_terms,
    )
    return evaluate_retrieval_results(
        case,
        results,
        top_k=top_k,
        min_chunk_recall=min_chunk_recall,
        min_term_recall=min_term_recall,
    )


def run_rag_eval(
    *,
    index_path: str | Path,
    cases_path: str | Path,
    top_k: int = 5,
    min_chunk_recall: float = 0.80,
    min_term_recall: float = 0.80,
    use_query_expansion: bool = True,
) -> RagEvalReport:
    if top_k < 1:
        raise ValueError("top_k must be >= 1")
    index = RagIndex.load(index_path)
    searcher = BM25RagSearch(index)
    retriever = EducationalRagRetriever(searcher) if use_query_expansion else None
    cases = load_rag_eval_cases(cases_path)
    results: list[RagEvalResult] = []
    for case in cases:
        if retriever is None:
            raw_results = searcher.search(case.query, top_k=top_k)
            result = evaluate_retrieval_results(
                case,
                raw_results,
                top_k=top_k,
                min_chunk_recall=min_chunk_recall,
                min_term_recall=min_term_recall,
            )
        elif retriever is not None:
            result = evaluate_rag_case(
                case,
                retriever,
                top_k=top_k,
                min_chunk_recall=min_chunk_recall,
                min_term_recall=min_term_recall,
            )
        results.append(result)

    count = len(results)
    def mean_at(result_key: str, k: str) -> float:
        return (
            sum(float(item[result_key][k]) for item in [item.to_dict() for item in results])
            / count
            if count
            else 0.0
        )

    query_types = sorted({item.query_type for item in results})
    by_query_type: dict[str, dict[str, float | int]] = {}
    for query_type in query_types:
        subset = [item for item in results if item.query_type == query_type]
        by_query_type[query_type] = {
            "count": len(subset),
            "chunk_recall": round(
                sum(item.chunk_recall for item in subset) / len(subset), 6
            ),
            "term_recall": round(
                sum(item.term_recall for item in subset) / len(subset), 6
            ),
            "exact_top1": round(
                sum(item.exact_top1 for item in subset) / len(subset), 6
            ),
            "mrr": round(
                sum(item.reciprocal_rank for item in subset) / len(subset), 6
            ),
            "pass_rate": round(sum(item.passed for item in subset) / len(subset), 6),
        }
    summary = {
        "count": count,
        "pass_rate": sum(item.passed for item in results) / count if count else 0.0,
        "chunk_recall": (
            sum(item.chunk_recall for item in results) / count if count else 0.0
        ),
        "term_recall": (
            sum(item.term_recall for item in results) / count if count else 0.0
        ),
        "exact_top1": (
            sum(item.exact_top1 for item in results) / count if count else 0.0
        ),
        "mrr": (
            sum(item.reciprocal_rank for item in results) / count if count else 0.0
        ),
        "citation_metadata_validity": (
            sum(item.citation_metadata_valid for item in results) / count
            if count
            else 0.0
        ),
        "average_duration_seconds": (
            sum(item.duration_seconds for item in results) / count if count else 0.0
        ),
        "chunk_recall_at_k": {
            key: mean_at("chunk_recall_at_k", key) for key in ("1", "3", "5")
            if str(top_k) >= key
        },
        "term_recall_at_k": {
            key: mean_at("term_recall_at_k", key) for key in ("1", "3", "5")
            if str(top_k) >= key
        },
        "by_query_type": by_query_type,
    }
    return RagEvalReport(
        index_id=index.index_id,
        retriever="query-expanded-bm25" if retriever is not None else "bm25",
        top_k=top_k,
        min_chunk_recall=min_chunk_recall,
        min_term_recall=min_term_recall,
        summary=summary,
        results=[item.to_dict() for item in results],
    )
