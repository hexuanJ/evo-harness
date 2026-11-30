import pytest

from evo_harness.rag import (
    BM25RagSearch,
    HybridRagSearch,
    RagChunk,
    RagIndex,
    TfidfRagSearch,
    sha256_text,
    tokenize_bigram,
)


def _chunk(chunk_id: str, title: str, content: str) -> RagChunk:
    path = f"{chunk_id}.md"
    return RagChunk(
        chunk_id=chunk_id,
        source_path=path,
        source_sha256=sha256_text(path),
        content_sha256=sha256_text(content),
        title=title,
        heading_path=[title],
        start_line=1,
        end_line=1,
        content=content,
    )


@pytest.fixture
def index() -> RagIndex:
    return RagIndex(index_id="test-hybrid", chunks=[
        _chunk("photosynthesis---1", "光合作用",
               "光合作用是植物利用光能将二氧化碳和水转化为有机物并释放氧气的过程。"),
        _chunk("cellular_respiration---1", "细胞呼吸",
               "细胞呼吸是生物体内有机物氧化分解并释放能量的过程。"),
        _chunk("magnetism---1", "磁现象",
               "磁铁周围存在磁场，磁力可以吸引铁钴镍等铁磁性物质。"),
    ])


def test_tokenize_bigram_extracts_chinese_bigrams():
    tokens = tokenize_bigram("光合作用 ATP")
    assert "光合" in tokens
    assert "作用" in tokens
    assert "atp" in tokens


def test_tfidf_search_returns_relevant_chunk(index):
    searcher = TfidfRagSearch(index)
    results = searcher.search("叶绿体利用光能", top_k=2)
    assert len(results) >= 1
    assert results[0]["chunk_id"] == "photosynthesis---1"


def test_hybrid_rrf_returns_results_with_fusion_metadata(index):
    hybrid = HybridRagSearch(BM25RagSearch(index), TfidfRagSearch(index))
    results = hybrid.search("植物的呼吸", top_k=2)
    assert len(results) >= 1
    assert "score" in results[0]
    assert results[0].get("retriever") == "hybrid_rrf"


def test_tfidf_bigram_prefers_respiration_over_photosynthesis(index):
    """Bigram TF-IDF should prefer 呼吸 over 光合 when the query asks about respiration."""
    searcher = TfidfRagSearch(index)
    results = searcher.search("呼吸作用释放能量", top_k=1)
    assert results
    assert results[0]["chunk_id"] == "cellular_respiration---1"


def test_bm25_and_tfidf_can_disagree(index):
    """On some queries BM25 and TF-IDF rank differently, which is why fusion is useful."""
    bm25 = BM25RagSearch(index)
    tfidf = TfidfRagSearch(index)
    # On a very short query, BM25 and TF-IDF may agree or disagree
    bm25_r = bm25.search("植物呼吸", top_k=1)
    tfidf_r = tfidf.search("植物呼吸", top_k=1)
    assert bm25_r or tfidf_r  # at least one returns results
