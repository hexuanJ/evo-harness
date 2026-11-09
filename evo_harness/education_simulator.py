"""Deterministic learner simulator for education episodes.

A static episode checks a known control path.  This simulator closes the loop:
it reads the actual tutor artefact, hard review, teacher rubric and mastery
state, then chooses the next learner action.  It is a repeatable synthetic
learner, not a claim about real-student behaviour.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .education import LearnerMemoryStore
from .education_eval import (
    EducationEpisodeRunner,
    EpisodeResult,
    EpisodeSpec,
    EpisodeTurnSpec,
)


@dataclass
class LearnerPersona:
    learner_id: str
    concept: str
    grade_band: str = "初中生"
    goal: str = "理解并能够自查核心概念"
    misconception: str | None = None
    required_terms: list[str] = field(default_factory=list)
    mastery_target: float = 0.75
    frustration_after_failures: int = 2
    max_turns: int = 5

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SimulatedTurn:
    turn_id: str
    learner_text: str
    decision: str
    decision_reason: str
    result: dict[str, Any]
    passed: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SimulationReport:
    simulation_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: float = field(default_factory=time.time)
    persona: dict[str, Any] = field(default_factory=dict)
    turns: list[dict[str, Any]] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)
    achieved_mastery: float = 0.0
    initial_mastery: float = 0.0
    mastery_gain: float = 0.0
    misconception_resolved: bool = False
    passed: bool = False
    stop_reason: str = ""
    duration_seconds: float = 0.0
    profile_path: str = ""
    monitor_path: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class EducationStudentSimulator:
    """Run explanation, mastery check and recovery as one adaptive episode."""

    def __init__(
        self,
        *,
        runner_builder,
        persona: LearnerPersona,
        report_root: str | Path | None = None,
    ):
        self.runner_builder = runner_builder
        self.persona = persona
        self.report_root = Path(report_root) if report_root else None

    def _spec(
        self,
        *,
        turn_id: str,
        text: str,
        require_evidence: bool,
        required_terms: list[str] | None = None,
    ) -> EpisodeSpec:
        turn = EpisodeTurnSpec(
            turn_id=turn_id,
            text=text,
            concept=self.persona.concept,
            required_evidence_terms=list(required_terms or []),
            required_output_terms=list(self.persona.required_terms),
            require_evidence=require_evidence,
            execute_graph=True,
            min_monitor_score=0.70,
            min_teacher_judge_score=0.75,
        )
        return EpisodeSpec(
            episode_id=f"simulated-{turn_id}",
            learner_id=self.persona.learner_id,
            grade_band=self.persona.grade_band,
            goal=self.persona.goal,
            turns=[turn],
        )

    @staticmethod
    def _turn_view(result: EpisodeResult) -> dict[str, Any]:
        turn = result.turns[-1]
        teacher = turn.teacher_review or {}
        graph = turn.graph_result or {}
        return {
            "episode": result.to_dict(),
            "monitor_score": float(turn.online_score.get("weighted_score", 0.0)),
            "hard_review_passed": (turn.output_review or {}).get("passed", False),
            "teacher_score": float(teacher.get("weighted_score", 0.0)),
            "teacher_parse_error": teacher.get("parse_error"),
            "graph_status": graph.get("status", "skipped"),
        }

    def _quality(
        self,
        view: dict[str, Any],
        *,
        has_teacher: bool,
    ) -> tuple[bool, str]:
        if view["graph_status"] != "completed":
            return False, "graph_did_not_complete"
        if not view["hard_review_passed"]:
            return False, "failed_education_output_contract"
        if view["monitor_score"] < 0.70:
            return False, "low_online_monitor_score"
        if has_teacher:
            if view["teacher_parse_error"]:
                return False, "teacher_review_parse_error"
            if view["teacher_score"] < 0.75:
                return False, "low_teacher_rubric_score"
        return True, "accepted_tutor_output"

    async def run(self, *, teacher_judge: bool = False) -> SimulationReport:
        started = time.time()
        runner = self.runner_builder()
        if runner.profile_root is None or runner.monitor_root is None:
            raise ValueError("simulator runner must provide profile and monitor roots")
        profile_root = Path(runner.profile_root)
        monitor_root = Path(runner.monitor_root)

        memory = LearnerMemoryStore(profile_root)
        profile = memory.load(self.persona.learner_id)
        initial_mastery = float(profile.mastery.get(self.persona.concept, 0.0))
        if self.persona.misconception:
            profile.misconceptions[self.persona.concept] = self.persona.misconception
            memory.save(profile)

        simulated: list[SimulatedTurn] = []
        consecutive_failures = 0
        stop_reason = "max_turns"
        next_action = ("ask_explanation", f"请讲解{self.persona.concept}")

        while len(simulated) < self.persona.max_turns:
            action, text = next_action
            result = await runner.run(
                self._spec(
                    turn_id=f"{action}-{len(simulated)+1}",
                    text=text,
                    require_evidence=action
                    in {"ask_explanation", "ask_simpler_explanation"},
                    required_terms=(
                        self.persona.required_terms
                        if action
                        in {"ask_explanation", "ask_simpler_explanation"}
                        else []
                    ),
                )
            )
            view = self._turn_view(result)
            quality, reason = self._quality(
                view,
                has_teacher=teacher_judge,
            )
            simulated.append(
                SimulatedTurn(
                    turn_id=result.turns[-1].turn_id,
                    learner_text=text,
                    decision=action,
                    decision_reason=reason,
                    result=view["episode"],
                    passed=result.passed,
                )
            )

            current = memory.load(self.persona.learner_id)
            mastery = float(current.mastery.get(self.persona.concept, 0.0))
            misconception_resolved = self.persona.concept not in current.misconceptions

            if not quality:
                consecutive_failures += 1
                if consecutive_failures >= self.persona.frustration_after_failures:
                    stop_reason = "learner_frustration_after_repeated_failure"
                    break
                next_action = (
                    "ask_simpler_explanation",
                    "还是不懂，请用更简单的方法再讲一次",
                )
                continue

            consecutive_failures = 0
            if action in {"ask_explanation", "ask_simpler_explanation"}:
                if mastery >= self.persona.mastery_target:
                    stop_reason = "mastery_target_reached"
                    break
                next_action = (
                    "report_understanding",
                    "现在懂了，请出几道题帮我检查",
                )
                continue

            if action == "report_understanding":
                if mastery >= self.persona.mastery_target and misconception_resolved:
                    stop_reason = "mastery_target_reached_and_misconception_resolved"
                else:
                    stop_reason = "mastery_check_did_not_confirm_learning"
                break

        final = memory.load(self.persona.learner_id)
        achieved = float(final.mastery.get(self.persona.concept, 0.0))
        misconception_resolved = self.persona.concept not in final.misconceptions
        turn_passes = [item.passed for item in simulated]
        metrics = {
            "turn_pass_rate": (
                sum(turn_passes) / len(turn_passes) if turn_passes else 0.0
            ),
            "average_monitor_score": (
                sum(
                    float(
                        item.result["turns"][-1]["online_score"]["weighted_score"]
                    )
                    for item in simulated
                )
                / len(simulated)
                if simulated
                else 0.0
            ),
            "teacher_judge_pass_rate": (
                sum(
                    float(
                        item.result["turns"][-1]["teacher_review"].get(
                            "weighted_score",
                            0.0,
                        )
                    )
                    >= 0.75
                    and item.result["turns"][-1]["teacher_review"].get("parse_error")
                    is None
                    for item in simulated
                )
                / len(simulated)
                if teacher_judge and simulated
                else 1.0
            ),
            "mastery_gain": achieved - initial_mastery,
        }
        passed = (
            stop_reason.startswith("mastery_target_reached")
            and achieved >= self.persona.mastery_target
            and (not self.persona.misconception or misconception_resolved)
            and all(turn_passes)
        )
        report = SimulationReport(
            persona=self.persona.to_dict(),
            turns=[item.to_dict() for item in simulated],
            metrics=metrics,
            achieved_mastery=achieved,
            initial_mastery=initial_mastery,
            mastery_gain=achieved - initial_mastery,
            misconception_resolved=misconception_resolved,
            passed=passed,
            stop_reason=stop_reason,
            duration_seconds=time.time() - started,
            profile_path=str(profile_root),
            monitor_path=str(monitor_root),
        )
        self.save(report)
        return report

    def save(self, report: SimulationReport) -> None:
        if self.report_root is None:
            runner = self.runner_builder()
            root = Path(runner.monitor_root).parent / "reports"
        else:
            root = self.report_root
        root.mkdir(parents=True, exist_ok=True)
        path = root / f"{report.simulation_id}.json"
        path.write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )
