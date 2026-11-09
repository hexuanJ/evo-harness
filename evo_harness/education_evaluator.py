"""Post-execution review for education tutor output.

The online monitor must not judge a routing plan alone.  This module extracts
the real graph artefact and reviews it against teaching contracts before the
score is persisted.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .education import EducationPlan


EXPLAIN_SECTIONS = ["核心定义", "类比", "关键点", "常见误解", "自测问题"]
QUIZ_SECTIONS = ["题目", "答案", "解析"]


@dataclass
class EducationOutputReview:
    output_type: str
    required_sections_present: bool
    missing_sections: list[str]
    required_term_coverage: float
    missing_required_terms: list[str]
    forbidden_terms_present: list[str]
    length: int
    min_chars: int
    max_chars: int | None
    has_analogy: bool
    misconception_addressed: bool
    grade_band_appropriate: bool
    unsupported_risk: float
    passed: bool
    issues: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _markdown_section(text: str, title: str) -> str:
    match = re.search(rf"^##\s+{re.escape(title)}\s*$", text, re.MULTILINE)
    if not match:
        return ""
    rest = text[match.end() :]
    next_heading = re.search(r"^##\s+", rest, re.MULTILINE)
    return (rest[: next_heading.start()] if next_heading else rest).strip()


def _tool_errors(trace_path: str | Path) -> int:
    path = Path(trace_path)
    if not path.exists():
        return 1
    errors = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        if event.get("type") != "graph.tool.finished":
            continue
        observation = event.get("data", {}).get("observation", {})
        if isinstance(observation, dict) and observation.get("ok") is False:
            errors += 1
    return errors


def _final_text(result: Any, workspace: Path) -> str:
    output = getattr(result, "final_output", result)
    if isinstance(output, dict):
        text = output.get("text")
        if isinstance(text, str):
            return text
        path_value = output.get("output_path") or output.get("path")
        if isinstance(path_value, str) and path_value:
            path = Path(path_value)
            if not path.is_absolute():
                path = workspace / path
            if path.is_file():
                return path.read_text(encoding="utf-8")
    return ""


def extract_graph_feedback(
    result: Any,
    *,
    workspace: Path,
    required_terms: list[str] | None = None,
) -> dict[str, Any]:
    """Turn a GraphRunResult into monitor-facing evidence."""

    final_text = _final_text(result, workspace)
    terms = list(dict.fromkeys(required_terms or []))
    state = getattr(result, "state", None)
    outputs = getattr(state, "outputs", {}) or {}
    for node_name in ("concept_planner", "quiz_planner"):
        planner_output = outputs.get(node_name, {})
        if isinstance(planner_output, dict):
            for key in ("essential_terms", "covered_terms"):
                terms.extend(str(item) for item in planner_output.get(key, []) or [])
    terms = list(dict.fromkeys(item for item in terms if item))
    grounded_terms = [term for term in terms if term and term in final_text]
    feedback: dict[str, Any] = {
        "final_text": final_text,
        "grounded_terms": grounded_terms,
        "required_terms": terms,
        "tool_errors": _tool_errors(getattr(result, "trace_path", "")),
        "status": str(getattr(result, "status", "unknown")),
        "executed_nodes": list(getattr(result, "executed_nodes", []) or []),
    }
    if not final_text:
        feedback["tool_errors"] = max(feedback["tool_errors"], 1)
    return feedback


def _grade_band_appropriate(text: str, grade_band: str, output_type: str) -> bool:
    if output_type != "explanation" or not text:
        return bool(text)
    sentences = [item.strip() for item in re.split(r"[。！？\n]", text) if item.strip()]
    average_sentence_length = (
        sum(len(item) for item in sentences) / len(sentences) if sentences else 0.0
    )
    # This is deliberately a conservative lexical proxy, not an LLM judgement.
    if grade_band in {"小学低年级", "小学高年级"}:
        return average_sentence_length <= 90
    return average_sentence_length <= 130


def review_education_output(
    *,
    plan: EducationPlan,
    final_text: str,
    evidence_terms: list[str] | None = None,
    required_terms: list[str] | None = None,
    forbidden_terms: list[str] | None = None,
    misconception_detail: str | None = None,
) -> EducationOutputReview:
    text = final_text.strip()
    output_type = (
        "quiz"
        if plan.graph_id == "edu.generate-quiz.graph"
        else "explanation"
    )
    required_sections = QUIZ_SECTIONS if output_type == "quiz" else EXPLAIN_SECTIONS
    missing_sections = [item for item in required_sections if not _markdown_section(text, item)]
    terms = list(dict.fromkeys((required_terms or []) + (evidence_terms or [])))
    if not terms:
        terms = [
            str(item)
            for item in plan.graph_inputs.get("focus_terms", [])
            if str(item)
        ]
    missing_required_terms = [term for term in terms if term not in text]
    coverage = (len(terms) - len(missing_required_terms)) / len(terms) if terms else 1.0
    present_forbidden = [term for term in forbidden_terms or [] if term in text]
    length = len(text)
    min_chars = 350 if output_type == "quiz" else 300
    max_chars = None if output_type == "quiz" else 650
    analogy_body = _markdown_section(text, "类比") if output_type == "explanation" else ""
    has_analogy = bool(analogy_body and ("像" in analogy_body or "类比" in analogy_body))
    misconception_body = (
        _markdown_section(text, "常见误解") if output_type == "explanation" else ""
    )
    misconception_addressed = (
        bool(misconception_body)
        and (
            misconception_detail is None
            or not misconception_detail.strip()
            or misconception_detail.strip()[:12] in misconception_body
            or "误解" in misconception_body
        )
    )
    grade_ok = _grade_band_appropriate(text, plan.graph_inputs.get("audience", "初中生"), output_type)
    unsupported_risk = min(1.0, (1.0 - coverage) * 0.7 + (0.3 if not plan.evidence_quality.get("sufficient") else 0.0))

    issues: list[str] = []
    if missing_sections:
        issues.append("missing_sections=" + ",".join(missing_sections))
    if missing_required_terms:
        issues.append("missing_terms=" + ",".join(missing_required_terms))
    if present_forbidden:
        issues.append("forbidden_terms=" + ",".join(present_forbidden))
    if length < min_chars:
        issues.append(f"too_short={length}<{min_chars}")
    if max_chars is not None and length > max_chars:
        issues.append(f"too_long={length}>{max_chars}")
    if output_type == "explanation" and not has_analogy:
        issues.append("analogy_missing_or_not_flagged")
    if output_type == "explanation" and not misconception_addressed:
        issues.append("misconceptions_not_addressed")
    if not grade_ok:
        issues.append("possibly_not_grade_band_appropriate")
    if unsupported_risk >= 0.45:
        issues.append(f"unsupported_risk={unsupported_risk:.2f}")

    passed = not issues
    return EducationOutputReview(
        output_type=output_type,
        required_sections_present=not missing_sections,
        missing_sections=missing_sections,
        required_term_coverage=coverage,
        missing_required_terms=missing_required_terms,
        forbidden_terms_present=present_forbidden,
        length=length,
        min_chars=min_chars,
        max_chars=max_chars,
        has_analogy=has_analogy,
        misconception_addressed=misconception_addressed,
        grade_band_appropriate=grade_ok,
        unsupported_risk=unsupported_risk,
        passed=passed,
        issues=issues,
    )
