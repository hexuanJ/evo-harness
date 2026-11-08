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

This is not yet a full hybrid RAG system.  There is no external embedding
service, vector database, cross-encoder reranker or live web ingestion.  The
next increment should add embeddings/hybrid retrieval behind the same
`rag_search` contract, plus recall@k and citation-accuracy metrics.
