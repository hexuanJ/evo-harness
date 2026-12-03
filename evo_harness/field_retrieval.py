"""Field-level retrieval: score evidence per planner field, not just overall.

The planner outputs six fields (definition, analogy, key_points,
misconceptions, questions, essential_terms).  Currently the system only
checks "is there enough evidence overall?" — it doesn't know WHICH field
is missing evidence.  Field-level retrieval solves this by scoring each
field independently using signal words.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Sequence

# Signal words per planner field (Chinese teaching material)
FIELD_SIGNAL_WORDS: dict[str, tuple[str, ...]] = {
    "definition": ("是", "指", "称为", "定义", "叫做", "本质"),
    "analogy": ("好比", "就像", "类似", "相当于", "可以看作"),
    "key_points": ("首先", "其次", "关键", "重要", "核心", "过程", "步骤"),
    "misconceptions": ("误", "容易混淆", "以为", "注意", "错误", "不是", "常见误解"),
    "questions": ("为什么", "如何", "什么", "？", "问题"),
    "essential_terms": ("叶绿体", "分子", "分母", "原子", "细胞", "基因"),  # domain terms
}

# Role tags for chunk classification (rule-based)
ROLE_SIGNALS: dict[str, tuple[str, ...]] = {
    "definition": ("是", "指", "称为", "定义", "叫做", "本质", "基本单位"),
    "process": ("过程", "步骤", "首先", "然后", "最后", "转化", "分解", "释放"),
    "misconception": ("误解", "错误", "不是", "容易混淆", "以为", "注意"),
    "example": ("例如", "比如", "比方", "举例"),
    "exercise": ("练习", "问题", "自测", "问答"),
}

CHINESE = re.compile(r"[\u4e00-\u9fff]")


def classify_chunk_role(content: str, title: str = "") -> list[str]:
    """Classify a chunk into semantic roles based on signal words in title and content."""
    text = (title + " " + content).lower()
    roles = []
    for role, signals in ROLE_SIGNALS.items():
        if any(sig in text for sig in signals):
            roles.append(role)
    if not roles:
        roles.append("general")
    return roles


@dataclass
class FieldCoverage:
    """Per-field evidence sufficiency for the planner."""

    definition: bool = False
    analogy: bool = False
    key_points: bool = False
    misconceptions: bool = False
    questions: bool = False
    essential_terms: bool = False

    @property
    def covered_count(self) -> int:
        return sum([self.definition, self.analogy, self.key_points,
                    self.misconceptions, self.questions, self.essential_terms])

    @property
    def coverage_ratio(self) -> float:
        return self.covered_count / 6.0

    @property
    def missing_fields(self) -> list[str]:
        all_fields = ["definition", "analogy", "key_points",
                      "misconceptions", "questions", "essential_terms"]
        return [f for f in all_fields if not getattr(self, f)]

    def to_dict(self) -> dict[str, Any]:
        return {
            "covered_count": self.covered_count,
            "coverage_ratio": round(self.coverage_ratio, 4),
            "missing_fields": self.missing_fields,
            **{f: getattr(self, f) for f in
               ["definition", "analogy", "key_points", "misconceptions",
                "questions", "essential_terms"]},
        }


def compute_field_coverage(
    query: str,
    results: Sequence[dict[str, Any]],
    *,
    required_terms: Sequence[str] = (),
) -> FieldCoverage:
    """Check which planner fields have supporting evidence in the retrieved chunks."""
    all_text = " ".join(
        str(r.get("content", "")) + " " + str(r.get("title", "")) for r in results
    ).lower()

    coverage = FieldCoverage()

    # Definition: query concept + definition signal words
    concept_chars = CHINESE.findall(query)[:4]
    concept_prefix = "".join(concept_chars[:2]) if concept_chars else ""
    if concept_prefix and concept_prefix in all_text:
        coverage.definition = True

    # Analogy: analogy signal words present
    if any(sig in all_text for sig in FIELD_SIGNAL_WORDS["analogy"]):
        coverage.analogy = True

    # Key points: process/key signal words present
    if any(sig in all_text for sig in FIELD_SIGNAL_WORDS["key_points"]):
        coverage.key_points = True

    # Misconceptions: misconception signal words present
    if any(sig in all_text for sig in FIELD_SIGNAL_WORDS["misconceptions"]):
        coverage.misconceptions = True

    # Questions: question signal words present
    if any(sig in all_text for sig in FIELD_SIGNAL_WORDS["questions"]):
        coverage.questions = True

    # Essential terms: required terms present
    if required_terms:
        covered = sum(1 for t in required_terms if t.lower() in all_text)
        coverage.essential_terms = covered >= len(required_terms) * 0.8
    else:
        coverage.essential_terms = True

    return coverage


def build_learner_query(
    base_query: str,
    *,
    misconceptions: Sequence[str] = (),
    mastery: float = 0.5,
) -> str:
    """Augment query with learner state signals.

    Rules:
    - Unresolved misconceptions → add misconception diagnostic keywords
    - mastery < 0.4 → bias toward definition/example chunks
    - mastery > 0.7 → bias toward process/misconception chunks
    """
    parts = [base_query]

    # Add misconception keywords (max 3)
    for misc in misconceptions[:3]:
        # Extract key diagnostic signal from misconception record
        misc_text = str(misc).strip()
        if len(misc_text) > 2:
            parts.append(misc_text[:8])  # first 8 chars as signal

    # Mastery-based bias
    if mastery < 0.4:
        parts.append("定义 例子")  # bias toward definitional content
    elif mastery > 0.7:
        parts.append("过程 误解")  # bias toward process/misconception content

    return " ".join(parts)


class FieldAwareReranker:
    """Re-rank BM25 candidates with field-level awareness.

    Standard reranker uses one score for all candidates.  This reranker
    additionally checks which planner fields each candidate supports,
    and boosts candidates that cover missing fields.
    """

    def __init__(
        self,
        base_searcher: Any,  # BM25RagSearch
        tfidf_searcher: Any,  # TfidfRagSearch
        *,
        candidate_pool: int = 10,
        tfidf_weight: float = 0.3,
        bm25_weight: float = 0.4,
        field_weight: float = 0.3,
    ):
        self.base = base_searcher
        self.tfidf = tfidf_searcher
        self.candidate_pool = candidate_pool
        self.tfidf_weight = tfidf_weight
        self.bm25_weight = bm25_weight
        self.field_weight = field_weight

    @property
    def index(self) -> Any:
        return self.base.index

    @staticmethod
    def _normalized(x: float, values: list[float]) -> float:
        lo, hi = min(values), max(values)
        return (x - lo) / (hi - lo) if hi > lo else 0.5

    def search(
        self,
        query: str,
        *,
        top_k: int = 4,
        filters: dict[str, str] | None = None,
        required_terms: Sequence[str] = (),
        misconceptions: Sequence[str] = (),
        mastery: float = 0.5,
    ) -> tuple[list[dict[str, Any]], FieldCoverage]:
        # Step 1: Enhanced query with learner state
        enhanced_query = build_learner_query(
            query, misconceptions=misconceptions, mastery=mastery
        )

        # Step 2: BM25 candidate pool
        candidates = self.base.search(
            enhanced_query, top_k=self.candidate_pool, filters=filters
        )
        if not candidates:
            return [], FieldCoverage()

        # Step 3: Score each candidate
        bm25_scores = [r.get("score", 0.0) for r in candidates]
        tfidf_scores = [
            self.tfidf.score(query, self._chunk_idx(r.get("chunk_id", "")))
            for r in candidates
        ]

        # Step 4: Compute field coverage per candidate
        # For each candidate, check which fields it alone can support
        field_scores = []
        for r in candidates:
            fc = compute_field_coverage(
                query, [r], required_terms=required_terms
            )
            field_scores.append(fc.coverage_ratio)

        # Step 5: Weighted fusion
        results = []
        for i, r in enumerate(candidates):
            norm_bm25 = self._normalized(bm25_scores[i], bm25_scores)
            norm_tfidf = self._normalized(tfidf_scores[i], tfidf_scores)
            fused = (
                self.bm25_weight * norm_bm25
                + self.tfidf_weight * norm_tfidf
                + self.field_weight * field_scores[i]
            )
            entry = dict(r)
            entry["rerank_score"] = round(fused, 6)
            entry["retriever"] = "field_aware_rerank"
            entry["field_coverage"] = field_scores[i]
            results.append(entry)

        results.sort(key=lambda x: (-x["rerank_score"], x.get("chunk_id", "")))
        for i, r in enumerate(results[:top_k], 1):
            r["rank"] = i

        # Compute overall field coverage for the selected set
        final_coverage = compute_field_coverage(
            query, results[:top_k], required_terms=required_terms
        )
        return results[:top_k], final_coverage

    def _chunk_idx(self, chunk_id: str) -> int:
        for i, c in enumerate(self.index.chunks):
            if c.chunk_id == chunk_id:
                return i
        return 0
