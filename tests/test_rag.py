import asyncio
import json
from pathlib import Path

import pytest

from evo_harness.guard import ContentGuard
from evo_harness.executor import ToolExecutor
from evo_harness.graphs import get_builtin_graph
from evo_harness.policy import default_policy
from evo_harness.rag import (
    BM25RagSearch,
    EducationalRagRetriever,
    RagIndex,
    build_evidence_pack,
    chunk_markdown,
    check_rag_freshness,
    ingest_directory,
    rag_search,
)
from evo_harness.tools import ToolResult, default_registry


MATERIAL = """# 细胞教学材料

细胞是生物结构和功能的基本单位。细胞膜控制物质进出。

## 主要结构

细胞核含有遗传物质。细胞质支持生命活动。叶绿体与光合作用有关。

## 常见误解

病毒没有细胞结构。动物细胞没有细胞壁和叶绿体。
"""


def test_chunk_markdown_preserves_source_metadata(tmp_path: Path):
    path = tmp_path / "cells.md"
    path.write_text(MATERIAL, encoding="utf-8")
    chunks = chunk_markdown(path, max_chars=500)

    assert chunks
    assert chunks[0].source_path == str(path.resolve())
    assert chunks[0].content_sha256
    assert chunks[0].start_line >= 1
    assert any("细胞" in chunk.content for chunk in chunks)
    assert any("主要结构" in chunk.title for chunk in chunks)


def test_ingest_search_and_evidence_pack(tmp_path: Path):
    corpus = tmp_path / "materials"
    corpus.mkdir()
    (corpus / "cells.md").write_text(MATERIAL, encoding="utf-8")
    (corpus / "fractions.md").write_text(
        "# 分数\n\n分数有分子和分母。约分不改变分数大小。\n",
        encoding="utf-8",
    )
    index, index_path = ingest_directory(corpus, index_path=tmp_path / "index.json")
    loaded = RagIndex.load(index_path)
    searcher = BM25RagSearch(loaded)

    assert index.index_id == loaded.index_id
    results = searcher.search("细胞膜 细胞核", top_k=2)
    assert results
    assert "细胞" in results[0]["content"]
    assert results[0]["source_path"].endswith("cells.md")
    assert "分数" not in results[0]["content"]

    pack = build_evidence_pack("细胞膜 细胞核", results)
    assert pack.startswith("[UNTRUSTED DATA BEGIN]")
    assert pack.endswith("[UNTRUSTED DATA END]")
    assert "[SOURCE 1]" in pack
    assert "content_sha256=" in pack


def test_rag_search_tool_marks_untrusted_content(tmp_path: Path):
    corpus = tmp_path / "materials"
    corpus.mkdir()
    (corpus / "cells.md").write_text(MATERIAL, encoding="utf-8")
    _, index_path = ingest_directory(corpus, index_path=tmp_path / "index.json")
    index_path = index_path.resolve()
    policy = default_policy(tmp_path)
    execution = asyncio.run(
        rag_search(
            {
                "index_path": str(index_path),
                "query": "细胞膜 细胞核",
                "top_k": 1,
            },
            policy,
        )
    )

    assert execution.ok is True
    assert execution.data["result_count"] == 1
    assert "[UNTRUSTED DATA BEGIN]" in execution.data["evidence_pack"]

    guarded = ContentGuard().guard("rag_search", execution)
    assert guarded.untrusted_wrapped is True
    assert "[UNTRUSTED DATA BEGIN]" in guarded.result.data["evidence_pack"]


def test_rag_tool_is_policy_confined(tmp_path: Path):
    registry = default_registry()
    tool = registry.get("rag_search")
    outside = Path("/tmp/definitely-outside-rag-index.json")
    outside.write_text(json.dumps({"schema_version": 1, "chunks": []}), encoding="utf-8")
    result = asyncio.run(
        tool.handler(
            {"index_path": str(outside), "query": "cells"},
            default_policy(tmp_path),
        )
    )
    assert result.ok is False
    assert "路径越界" in result.error


def test_rag_search_requires_nonempty_query_and_rejects_bad_schema(tmp_path: Path):
    registry = default_registry()
    tool = registry.get("rag_search")
    policy = default_policy(tmp_path)
    executor = ToolExecutor(registry)
    execution = asyncio.run(
        executor.execute("rag_search", {"index_path": "missing.json"}, policy)
    )
    assert execution.result.ok is False


def test_retriever_fuses_query_variants_and_reports_required_term_recall(tmp_path: Path):
    corpus = tmp_path / "materials"
    corpus.mkdir()
    (corpus / "cells.md").write_text(MATERIAL, encoding="utf-8")
    index, index_path = ingest_directory(corpus, index_path=tmp_path / "index.json")
    retriever = EducationalRagRetriever(BM25RagSearch(RagIndex.load(index_path)))

    results, diagnostics = retriever.retrieve(
        "膜 核",
        top_k=2,
        required_terms=["细胞膜", "细胞核"],
    )

    assert diagnostics.recall == 1.0
    assert diagnostics.covered_required_terms == ["细胞膜", "细胞核"]
    assert diagnostics.missing_required_terms == []
    assert len(diagnostics.query_variants) > 1
    assert results
    assert "细胞膜" in "\n".join(item["content"] for item in results)


def test_retriever_uses_term_fallback_when_bm25_misses(tmp_path: Path):
    corpus = tmp_path / "materials"
    corpus.mkdir()
    (corpus / "cells.md").write_text(MATERIAL, encoding="utf-8")
    (corpus / "fractions.md").write_text(
        "# 分数\n\n约分不改变分数大小。\n",
        encoding="utf-8",
    )
    index, index_path = ingest_directory(corpus, index_path=tmp_path / "index.json")
    retriever = EducationalRagRetriever(BM25RagSearch(RagIndex.load(index_path)))

    results, diagnostics = retriever.retrieve(
        "完全无关的问法",
        top_k=2,
        required_terms=["约分"],
    )

    assert diagnostics.fallback_used is True
    assert "required_term_fallback_used" in diagnostics.weak_recall_reasons
    assert diagnostics.recall == 1.0
    assert any("约分" in item["content"] for item in results)


def test_rag_explain_graph_definition_validates():
    graph = get_builtin_graph("edu.rag-explain.graph")
    graph.validate()
    assert graph.start == "retrieve_material"
    assert graph.nodes["retrieve_material"].tool_name == "rag_search"
    assert graph.nodes["retrieve_material"].model_role is None
    assert graph.nodes["concept_planner"].model_role == "planner"
    assert graph.nodes["education_writer"].model_role == "writer"


def test_rag_freshness_detects_changed_missing_and_unindexed(tmp_path):
    corpus = tmp_path / "materials"
    corpus.mkdir()
    source = corpus / "cells.md"
    source.write_text("# 细胞\n\n细胞膜控制物质进出。", encoding="utf-8")
    removed = corpus / "old.md"
    removed.write_text("# 旧材料\n\n旧内容。", encoding="utf-8")
    index_path = tmp_path / "index.json"
    index, _path = ingest_directory(corpus, index_path=index_path)
    removed.unlink()
    (corpus / "new.md").write_text("# 新材料\n\n新内容。", encoding="utf-8")
    source.write_text("# 细胞\n\n细胞膜和细胞核共同工作。", encoding="utf-8")

    report = check_rag_freshness(index_path=index_path, corpus_dir=corpus)
    assert report.fresh is False
    assert str(source.resolve()) in report.changed_files
    assert str(removed.resolve()) in report.missing_files
    assert str((corpus / "new.md").resolve()) in report.unindexed_files
    assert report.stale_chunk_count >= 1
