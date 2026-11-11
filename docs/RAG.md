# Education RAG Module

`EvoHarness RAG` is a local, traceable material-retrieval module.  v0.15 uses
deterministic BM25 so retrieval can be tested without an embedding provider.

## Build index

```bash
evo-harness rag ingest \
  --corpus-dir ./workspace/edu/materials \
  --index-path ./workspace/.evo/rag_index.json \
  --max-chars 1200
```

The index stores:

```json
{
  "chunk_id": "cells---1-1",
  "source_path": "workspace/edu/materials/cells.md",
  "source_sha256": "...",
  "content_sha256": "...",
  "heading_path": ["细胞教学材料", "主要结构"],
  "start_line": 1,
  "end_line": 24,
  "content": "...",
  "tags": {}
}
```

## Search

```bash
evo-harness rag search '细胞膜 细胞核' --top-k 3
```

Each result includes source path, source hash, chunk hash, heading path, line
range, BM25 score and content.  `--evidence-only` renders a delimited evidence
pack for LLM input.

## Graph

`edu.rag-explain.graph` runs:

```text
rag_search -> education planner -> education writer
```

Retrieved evidence is framed as untrusted data.  The planner is instructed to
use only evidence facts and preserve source terminology.

## Current boundary

Retrieval is now benchmarked with `evo-harness rag eval` using recall@k, term
recall, exact top-1, MRR and citation metadata validity.  This is still not a
full hybrid RAG system: there is no external embedding service, vector database,
cross-encoder reranker or live web ingestion.  The next increment should compare
embedding/hybrid retrieval against the existing deterministic baseline on the
same cases and report unsupported-span rate separately.

## Retrieval benchmark

Create JSONL cases:

```json
{
  "case_id": "cells",
  "query": "细胞 结构 细胞膜 细胞核",
  "expected_chunk_ids": ["cells---1-1"],
  "required_terms": ["细胞膜", "细胞核"]
}
```

Run:

```bash
evo-harness rag eval \
  --cases evals/rag/education_retrieval_cases.jsonl \
  --index-path ./workspace/.evo/rag_index.json \
  --top-k 3
```

There are two suites.

### Five-case contract suite

```text
chunk recall@3 = 1.0000
term recall@3 = 1.0000
exact top-1 = 0.8000
MRR = 0.9000
citation metadata validity = 1.0000
```

The current corpus is small and curated; this is a retrieval-contract regression,
not a claim about large-corpus retrieval quality.

### 24-document hard suite

`evals/rag/education_retrieval_hard_cases.jsonl` contains 25 queries across
synonym, abbreviation, multi-hop, cross-document, noise and terminology types.
The corpus has 24 Markdown documents.

| Retriever | recall@3 | exact top-1 | MRR | citation metadata validity |
|---|---:|---:|---:|---:|
| query-expanded BM25 | 1.0000 | 0.9200 | 0.9533 | 1.0000 |
| pure BM25 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |

Per-type result shows the useful negative finding:

| Query type | Expanded exact top-1 | Pure BM25 exact top-1 |
|---|---:|---:|
| noise | 0.6000 | 1.0000 |

Query expansion preserves recall@3 but hurts precision on short noise-heavy
queries in this corpus. Therefore it should not be auto-promoted as a global
replacement; route it by query type or test hybrid retrieval against this suite.
