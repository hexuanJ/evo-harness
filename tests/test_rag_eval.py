import json
from pathlib import Path

from evo_harness.rag import ingest_directory
from evo_harness.rag_eval import load_rag_eval_cases, run_rag_eval


MATERIAL = """# 细胞

细胞膜控制物质进出。细胞核含有遗传物质。
"""


def test_rag_eval_reports_recall_mrr_and_citation_contract(tmp_path: Path):
    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "cells.md").write_text(MATERIAL, encoding="utf-8")
    index_path = tmp_path / "index.json"
    index, _path = ingest_directory(materials, index_path=index_path)
    chunk_id = index.chunks[0].chunk_id

    cases_path = tmp_path / "cases.json"
    cases_path.write_text(
        json.dumps(
            [
                {
                    "case_id": "cells",
                    "query": "细胞结构",
                    "expected_chunk_ids": [chunk_id],
                    "required_terms": ["细胞膜", "细胞核"],
                }
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    cases = load_rag_eval_cases(cases_path)
    report = run_rag_eval(
        index_path=index_path,
        cases_path=cases_path,
        top_k=3,
        min_chunk_recall=0.8,
        min_term_recall=0.8,
        use_query_expansion=True,
    )

    assert report.summary["count"] == 1
    assert report.summary["chunk_recall"] == 1.0
    assert report.summary["term_recall"] == 1.0
    assert report.summary["exact_top1"] == 1.0
    assert report.summary["mrr"] == 1.0
    assert report.summary["citation_metadata_validity"] == 1.0
    assert report.results[0]["passed"] is True
    assert cases[0].case_id == "cells"


def test_rag_eval_without_query_expansion_uses_same_contract(tmp_path: Path):
    materials = tmp_path / "materials"
    materials.mkdir()
    (materials / "cells.md").write_text(MATERIAL, encoding="utf-8")
    index_path = tmp_path / "index.json"
    index, _path = ingest_directory(materials, index_path=index_path)
    cases_path = tmp_path / "cases.jsonl"
    cases_path.write_text(
        json.dumps(
            {
                "case_id": "bm25-only",
                "query": "细胞膜",
                "expected_chunk_ids": [index.chunks[0].chunk_id],
                "required_terms": ["细胞膜"],
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    report = run_rag_eval(
        index_path=index_path,
        cases_path=cases_path,
        top_k=1,
        use_query_expansion=False,
    )
    assert report.retriever == "bm25"
    assert report.summary["chunk_recall"] == 1.0
    assert report.summary["citation_metadata_validity"] == 1.0
