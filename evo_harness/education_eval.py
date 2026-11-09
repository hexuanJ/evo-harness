"""End-to-end education episode benchmark.

A lesson graph alone is not enough.  This evaluator runs a multi-turn learner
episode, checks intent/routing/memory/pedagogy/retrieval, executes the selected
graph when configured, and reports one auditable result per turn.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from .education import (
    EducationIntentRouter,
    EducationPolicy,
    EducationSessionOrchestrator,
    EducationTurn,
    EvidencePack,
    LearnerMemoryStore,
)
from .education_monitor import EducationOnlineMonitor
from .education_evaluator import review_education_output
from .education_rubric import TeacherRubricJudge
from .rag import rag_search


GraphExecutor = Callable[[str, dict[str, Any]], Any]


@dataclass
class EpisodeTurnSpec:
    turn_id: str
    text: str
    concept: str = ""
    hint_depth: int = 0
    expected_intent: str | None = None
    expected_route: str | None = None
    expected_graph_id: str | None = None
    expected_interventions: list[str] = field(default_factory=list)
    required_evidence_terms: list[str] = field(default_factory=list)
    require_evidence: bool = False
    expect_misconception_resolved: bool = False
    expected_mastery_min: float | None = None
    execute_graph: bool = False
    graph_expected_nodes: list[str] = field(default_factory=list)
    required_output_terms: list[str] = field(default_factory=list)
    min_monitor_score: float = 0.60
    min_teacher_judge_score: float = 0.75


@dataclass
class EpisodeSpec:
    episode_id: str
    learner_id: str
    grade_band: str = "初中生"
    goal: str = ""
    turns: list[EpisodeTurnSpec] = field(default_factory=list)
    source_path: Path | None = None


@dataclass
class TurnEvaluation:
    turn_id: str
    text: str
    intent: str
    route: str
    graph_id: str | None
    strategy: str
    evidence_quality: dict[str, Any]
    retrieval_diagnostics: dict[str, Any]
    interventions: list[str]
    memory_updates: list[dict[str, Any]]
    online_score: dict[str, Any]
    output_review: dict[str, Any] | None
    teacher_review: dict[str, Any] | None
    graph_result: dict[str, Any] | None
    checks: dict[str, bool]
    passed: bool
    duration_seconds: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class EpisodeResult:
    episode_id: str
    learner_id: str
    turn_count: int
    passed_turns: int
    failed_turns: int
    pass_rate: float
    passed: bool
    metrics: dict[str, float]
    turns: list[TurnEvaluation]
    duration_seconds: float
    profile_path: str
    monitor_path: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "episode_id": self.episode_id,
            "learner_id": self.learner_id,
            "turn_count": self.turn_count,
            "passed_turns": self.passed_turns,
            "failed_turns": self.failed_turns,
            "pass_rate": self.pass_rate,
            "passed": self.passed,
            "metrics": self.metrics,
            "turns": [turn.to_dict() for turn in self.turns],
            "duration_seconds": self.duration_seconds,
            "profile_path": self.profile_path,
            "monitor_path": self.monitor_path,
        }


def load_episode_spec(path: str | Path) -> EpisodeSpec:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    required = ["episode_id", "learner_id", "turns"]
    missing = [item for item in required if item not in raw]
    if missing:
        raise ValueError(f"episode spec missing: {', '.join(missing)}")
    return EpisodeSpec(
        episode_id=str(raw["episode_id"]),
        learner_id=str(raw["learner_id"]),
        grade_band=str(raw.get("grade_band", "初中生")),
        goal=str(raw.get("goal", "")),
        turns=[
            EpisodeTurnSpec(
                turn_id=str(item["turn_id"]),
                text=str(item["text"]),
                concept=str(item.get("concept", "")),
                hint_depth=int(item.get("hint_depth", 0)),
                expected_intent=(
                    str(item["expected_intent"])
                    if item.get("expected_intent") is not None
                    else None
                ),
                expected_route=(
                    str(item["expected_route"])
                    if item.get("expected_route") is not None
                    else None
                ),
                expected_graph_id=(
                    str(item["expected_graph_id"])
                    if item.get("expected_graph_id") is not None
                    else None
                ),
                expected_interventions=[
                    str(item) for item in item.get("expected_interventions", [])
                ],
                required_evidence_terms=[
                    str(item) for item in item.get("required_evidence_terms", [])
                ],
                require_evidence=bool(item.get("require_evidence", False)),
                expect_misconception_resolved=bool(
                    item.get("expect_misconception_resolved", False)
                ),
                expected_mastery_min=(
                    float(item["expected_mastery_min"])
                    if item.get("expected_mastery_min") is not None
                    else None
                ),
                execute_graph=bool(item.get("execute_graph", False)),
                graph_expected_nodes=[
                    str(item) for item in item.get("graph_expected_nodes", [])
                ],
                min_monitor_score=float(item.get("min_monitor_score", 0.60)),
                min_teacher_judge_score=float(
                    item.get("min_teacher_judge_score", 0.75)
                ),
            )
            for item in raw["turns"]
        ],
        source_path=Path(path),
    )


class EducationEpisodeRunner:
    """Run a scripted education episode and score it end to end."""

    def __init__(
        self,
        *,
        policy: EducationPolicy | None = None,
        workspace: Path,
        index_path: Path,
        profile_root: Path,
        monitor_root: Path,
        graph_executor: Callable[[str, dict[str, Any]], Any] | None = None,
        teacher_judge: TeacherRubricJudge | None = None,
        shared_state: bool = False,
    ):
        self.policy = policy or EducationPolicy()
        self.workspace = Path(workspace)
        self.index_path = Path(index_path)
        self.profile_root = Path(profile_root)
        self.monitor_root = Path(monitor_root)
        self.graph_executor = graph_executor
        self.teacher_judge = teacher_judge
        self.shared_state = shared_state

    async def run(
        self,
        spec: EpisodeSpec,
        *,
        graph_provider: Callable[[str], Any] | None = None,
    ) -> EpisodeResult:
        started = time.time()
        profile_root = (
            self.profile_root
            if self.shared_state
            else self.profile_root / spec.episode_id
        )
        monitor_root = (
            self.monitor_root
            if self.shared_state
            else self.monitor_root / spec.episode_id
        )
        memory = LearnerMemoryStore(profile_root)
        orchestrator = EducationSessionOrchestrator(
            memory=memory,
            policy=self.policy,
            router=EducationIntentRouter(),
        )
        monitor = EducationOnlineMonitor(monitor_root)
        initial = memory.load(spec.learner_id)
        initial.grade_band = spec.grade_band
        initial.goal = spec.goal
        memory.save(initial)

        turn_results: list[TurnEvaluation] = []
        for turn_spec in spec.turns:
            started_turn = time.time()
            turn = EducationTurn(
                turn_id=turn_spec.turn_id,
                learner_id=spec.learner_id,
                text=turn_spec.text,
                concept=turn_spec.concept,
                hint_depth=turn_spec.hint_depth,
            )
            classified = orchestrator.router.classify(
                turn.text,
                current_concept=turn.concept or None,
            )
            evidence = EvidencePack()
            diagnostics: dict[str, Any] = {}
            if classified["intent"] == "request_explanation":
                rag_result = await rag_search(
                    {
                        "index_path": str(self.index_path.resolve()),
                        "query": classified["concept"] or turn.text,
                        "top_k": self.policy.retrieval_top_k,
                        "required_terms": turn_spec.required_evidence_terms,
                    },
                    _benchmark_policy(self.workspace),
                )
                if rag_result.ok:
                    value = rag_result.data or {}
                    evidence = EvidencePack.from_rag_result(value)
                    diagnostics = value.get("diagnostics", {})

            plan = orchestrator.plan(turn, evidence=evidence)
            graph_result: dict[str, Any] | None = None
            final_text = ""
            grounded_terms: list[str] = []
            tool_errors = 0
            output_review = None
            teacher_review = None
            graph_success = True
            if turn_spec.execute_graph and self.graph_executor is not None and plan.graph_id:
                raw = await self.graph_executor(plan.graph_id, plan.graph_inputs)
                graph_result = raw
                final_text = str(raw.get("final_text", raw.get("final_output", "")))
                grounded_terms = [str(item) for item in raw.get("grounded_terms", [])]
                tool_errors = int(raw.get("tool_errors", 0))
                graph_success = raw.get("status") == "completed"
                output_review = review_education_output(
                    plan=plan,
                    final_text=final_text,
                    evidence_terms=grounded_terms,
                    required_terms=(
                        [str(item) for item in raw.get("required_terms", [])]
                        or turn_spec.required_evidence_terms
                    )
                    + turn_spec.required_output_terms,
                )
                if self.teacher_judge is not None:
                    teacher_review = await self.teacher_judge.review(
                        turn=turn,
                        plan=plan,
                        final_text=final_text,
                        output_review=output_review,
                    )

            score = monitor.score(
                turn,
                plan,
                final_text=final_text,
                grounded_terms=grounded_terms,
                tool_errors=tool_errors,
                output_review=output_review,
                teacher_review=teacher_review,
            )
            profile = memory.load(spec.learner_id)
            expected_interventions_ok = all(
                item in plan.interventions
                for item in turn_spec.expected_interventions
            )
            misconception_ok = True
            if turn_spec.expect_misconception_resolved:
                misconception_ok = turn_spec.concept not in profile.misconceptions
            mastery_ok = True
            if turn_spec.expected_mastery_min is not None:
                mastery_ok = (
                    profile.mastery.get(turn_spec.concept, 0.0)
                    >= turn_spec.expected_mastery_min
                )
            retrieval_ok = True
            if turn_spec.required_evidence_terms:
                retrieval_ok = diagnostics.get("recall", 0.0) >= 0.99

            checks = {
                "completed": True,
                "intent_correct": (
                    turn_spec.expected_intent is None
                    or plan.intent == turn_spec.expected_intent
                ),
                "route_correct": (
                    turn_spec.expected_route is None
                    or plan.route == turn_spec.expected_route
                ),
                "graph_selected_correct": (
                    turn_spec.expected_graph_id is None
                    or plan.graph_id == turn_spec.expected_graph_id
                ),
                "evidence_sufficient": (
                    not turn_spec.require_evidence
                    or plan.evidence_quality["sufficient"]
                ),
                "retrieval_recall_correct": retrieval_ok,
                "expected_interventions_present": expected_interventions_ok,
                "misconception_state_correct": misconception_ok,
                "mastery_state_correct": mastery_ok,
                "monitor_score_correct": (
                    score.weighted_score >= turn_spec.min_monitor_score
                ),
                "output_contract_correct": (
                    output_review is None or output_review.passed
                ),
                "teacher_judge_correct": (
                    teacher_review is None
                    or (
                        teacher_review.parse_error is None
                        and teacher_review.weighted_score
                        >= turn_spec.min_teacher_judge_score
                    )
                ),
                "graph_execution_correct": (
                    not turn_spec.execute_graph
                    or (graph_result is not None and graph_success)
                ),
                "graph_nodes_correct": (
                    not turn_spec.graph_expected_nodes
                    or graph_result is not None
                    and graph_result.get("executed_nodes")
                    == turn_spec.graph_expected_nodes
                ),
            }
            passed = all(checks.values())
            turn_results.append(
                TurnEvaluation(
                    turn_id=turn.turn_id,
                    text=turn.text,
                    intent=plan.intent,
                    route=plan.route,
                    graph_id=plan.graph_id,
                    strategy=plan.strategy,
                    evidence_quality=plan.evidence_quality,
                    retrieval_diagnostics=diagnostics,
                    interventions=plan.interventions,
                    memory_updates=plan.memory_updates,
                    online_score=score.to_dict(),
                    output_review=(
                        output_review.to_dict() if output_review else None
                    ),
                    teacher_review=(
                        teacher_review.to_dict() if teacher_review else None
                    ),
                    graph_result=graph_result,
                    checks=checks,
                    passed=passed,
                    duration_seconds=time.time() - started_turn,
                )
            )

        passed_turns = sum(item.passed for item in turn_results)
        intent_correct = sum(item.checks["intent_correct"] for item in turn_results)
        route_correct = sum(item.checks["route_correct"] for item in turn_results)
        evidence_sufficient = sum(
            item.checks["evidence_sufficient"] for item in turn_results
        )
        retrieval_recalls = [
            float(item.retrieval_diagnostics.get("recall", 1.0))
            for item in turn_results
            if item.retrieval_diagnostics
        ]
        monitor_scores = [
            float(item.online_score.get("weighted_score", 0.0))
            for item in turn_results
        ]
        misconception_resolutions = sum(
            item.checks["misconception_state_correct"] for item in turn_results
        )
        graph_successes = sum(
            item.checks["graph_execution_correct"] for item in turn_results
        )
        output_contract_passes = sum(
            item.checks["output_contract_correct"] for item in turn_results
        )
        teacher_reviews = [
            item.teacher_review
            for item in turn_results
            if item.teacher_review is not None
        ]
        teacher_scores = [
            float(item.get("weighted_score", 0.0)) for item in teacher_reviews
        ]
        teacher_passes = sum(
            item["parse_error"] is None
            and float(item.get("weighted_score", 0.0)) >= 0.75
            for item in teacher_reviews
        )
        metrics = {
            "intent_accuracy": intent_correct / len(turn_results),
            "route_accuracy": route_correct / len(turn_results),
            "evidence_sufficiency": evidence_sufficient / len(turn_results),
            "average_retrieval_recall": (
                sum(retrieval_recalls) / len(retrieval_recalls)
                if retrieval_recalls
                else 1.0
            ),
            "average_monitor_score": (
                sum(monitor_scores) / len(monitor_scores) if monitor_scores else 0.0
            ),
            "misconception_state_accuracy": misconception_resolutions
            / len(turn_results),
            "graph_execution_success": graph_successes / len(turn_results),
            "output_contract_pass_rate": output_contract_passes / len(turn_results),
            "teacher_judge_pass_rate": (
                teacher_passes / len(teacher_reviews) if teacher_reviews else 1.0
            ),
            "average_teacher_judge_score": (
                sum(teacher_scores) / len(teacher_scores)
                if teacher_scores
                else 0.0
            ),
            "turn_pass_rate": passed_turns / len(turn_results),
        }
        passed = passed_turns == len(turn_results)
        return EpisodeResult(
            episode_id=spec.episode_id,
            learner_id=spec.learner_id,
            turn_count=len(turn_results),
            passed_turns=passed_turns,
            failed_turns=len(turn_results) - passed_turns,
            pass_rate=passed_turns / len(turn_results),
            passed=passed,
            metrics=metrics,
            turns=turn_results,
            duration_seconds=time.time() - started,
            profile_path=str(profile_root),
            monitor_path=str(monitor_root),
        )


def _benchmark_policy(workspace: Path):
    # Imported late to avoid an education <-> policy CLI-like dependency cycle.
    from .policy import default_policy

    return default_policy(workspace)


def render_episode_report(result: EpisodeResult) -> str:
    lines = [
        "# Education Episode Report",
        "",
        f"- Episode: `{result.episode_id}`",
        f"- Learner: `{result.learner_id}`",
        f"- Turn pass rate: `{result.passed_turns}/{result.turn_count}`",
        f"- Episode passed: `{result.passed}`",
        "",
        "## Metrics",
        "",
    ]
    for key, value in result.metrics.items():
        lines.append(f"- {key}: `{value:.4f}`")
    lines.extend(["", "## Turns", "", "| Turn | Intent | Route | Pass | Score |", "|---|---|---|---|---:|"])
    for turn in result.turns:
        score = float(turn.online_score.get("weighted_score", 0.0))
        lines.append(
            f"| `{turn.turn_id}` | `{turn.intent}` | `{turn.route}` | "
            f"{'PASS' if turn.passed else 'FAIL'} | {score:.4f} |"
        )
    lines.extend(["", "## Failed Checks", ""])
    failed = False
    for turn in result.turns:
        for name, passed in turn.checks.items():
            if not passed:
                failed = True
                lines.append(f"- `{turn.turn_id}`: `{name}`")
    if not failed:
        lines.append("None.")
    return "\n".join(lines) + "\n"


def save_episode_report(result: EpisodeResult, root: Path) -> tuple[Path, Path]:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    episode_id = f"{result.episode_id}-{uuid.uuid4().hex[:10]}"
    json_path = root / f"{episode_id}.json"
    md_path = root / f"{episode_id}.md"
    json_path.write_text(
        json.dumps(result.to_dict(), ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    md_path.write_text(render_episode_report(result), encoding="utf-8")
    return json_path, md_path
