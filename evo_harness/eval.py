from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

from .loop import AgentLoop, AgentRunResult
from .skills import SkillRegistry, SkillValidationError
from .verifiers import EvalCase, EvalTarget, run_verifiers


@dataclass
class EvalReport:
    eval_id: str
    run_id: str
    skill_id: str
    skill_version: str
    case_id: str
    status: str
    passed: bool
    passed_checks: int
    total_checks: int
    duration_seconds: float
    inputs: dict[str, Any]
    verifications: list[dict[str, Any]]
    trace_path: str | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class EvalCaseError(ValueError):
    """Raised when an eval case JSON is malformed."""


def load_eval_case(path: Path) -> EvalCase:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise EvalCaseError(f"cannot read eval case {path}: {exc}") from exc

    required = ["case_id", "skill_id", "inputs"]
    missing = [key for key in required if key not in raw]
    if missing:
        raise EvalCaseError(f"eval case {path} missing fields: {', '.join(missing)}")

    return EvalCase(
        case_id=str(raw["case_id"]),
        skill_id=str(raw["skill_id"]),
        inputs=dict(raw.get("inputs", {})),
        verifiers=list(raw.get("verifiers", [])),
        required_sections=list(raw.get("required_sections", [])),
        must_read_material=bool(raw.get("must_read_material", False)),
        material_path=raw.get("material_path"),
        must_not_write_outside_output=bool(
            raw.get("must_not_write_outside_output", True)
        ),
        output_path=raw.get("output_path"),
        min_chars=int(raw.get("min_chars", 1)),
        rubric=dict(raw.get("rubric", {})),
        source_path=path,
    )


def list_eval_cases(evals_dir: Path, skill_id: str | None = None) -> list[EvalCase]:
    root = Path(evals_dir)
    paths = sorted(root.glob("**/*.json")) if root.exists() else []
    cases = [load_eval_case(path) for path in paths if path.name != "rubric.json"]
    if skill_id is None:
        return cases
    return [case for case in cases if case.skill_id == skill_id]


class EvalRunner:
    """Run a skill against business cases and score hard verifiers."""

    def __init__(
        self,
        agent_builder: Callable[[Path], AgentLoop],
        skills_dir: Path,
        evals_dir: Path,
        reports_dir: Path = Path(".evo/evals"),
    ):
        self.agent_builder = agent_builder
        self.skills_dir = Path(skills_dir)
        self.evals_dir = Path(evals_dir)
        self.reports_dir = Path(reports_dir)

    async def run_case(
        self,
        case: EvalCase,
        workspace: Path,
        inputs_override: dict[str, Any] | None = None,
    ) -> EvalReport:
        started = time.time()
        eval_id = uuid.uuid4().hex
        try:
            registry = SkillRegistry(self.skills_dir)
            skill = registry.get(case.skill_id)
            inputs = dict(case.inputs)
            inputs.update(inputs_override or {})

            # Keep the case reusable while allowing CLI-specific overrides.
            case = EvalCase(
                **{
                    **asdict(case),
                    "source_path": case.source_path,
                    "inputs": inputs,
                }
            )
            rendered_task = skill.render_task(inputs)
        except (KeyError, SkillValidationError) as exc:
            report = self._error_report(
                eval_id=eval_id,
                case=case,
                skill_id=case.skill_id,
                skill_version="unknown",
                started=started,
                error=f"{type(exc).__name__}: {exc}",
            )
            self._save_report(report)
            return report

        agent = self.agent_builder(workspace)

        try:
            result: AgentRunResult | None = await agent.run(rendered_task, skill=skill)
        except Exception as exc:
            report = self._error_report(
                eval_id=eval_id,
                case=case,
                skill_id=skill.id,
                skill_version=skill.version,
                started=started,
                error=f"{type(exc).__name__}: {exc}",
            )
            self._save_report(report)
            return report

        target = EvalTarget(
            workspace=workspace,
            final_message=result.final_message,
            tool_calls=result.tool_calls,
            events=result.events,
        )
        verifications = run_verifiers(case, target)
        passed_checks = sum(item.passed for item in verifications)
        report = EvalReport(
            eval_id=eval_id,
            run_id=result.run_id,
            skill_id=skill.id,
            skill_version=skill.version,
            case_id=case.case_id,
            status="passed" if passed_checks == len(verifications) else "failed",
            passed=passed_checks == len(verifications),
            passed_checks=passed_checks,
            total_checks=len(verifications),
            duration_seconds=round(time.time() - started, 6),
            inputs=inputs,
            verifications=[item.to_dict() for item in verifications],
            trace_path=f".evo/runs/{result.run_id}.jsonl",
        )
        self._save_report(report)
        return report

    async def run_skill(
        self,
        skill_id: str,
        workspace: Path,
        inputs_override: dict[str, Any] | None = None,
        limit: int | None = None,
    ) -> list[EvalReport]:
        cases = list_eval_cases(self.evals_dir, skill_id)
        if limit is not None:
            cases = cases[:limit]

        reports: list[EvalReport] = []
        for case in cases:
            reports.append(await self.run_case(case, workspace, inputs_override))
        return reports

    def _error_report(
        self,
        eval_id: str,
        case: EvalCase,
        skill_id: str,
        skill_version: str,
        started: float,
        error: str,
    ) -> EvalReport:
        verification = {
            "name": "run_without_exception",
            "passed": False,
            "details": error,
        }
        return EvalReport(
            eval_id=eval_id,
            run_id="",
            skill_id=skill_id,
            skill_version=skill_version,
            case_id=case.case_id,
            status="error",
            passed=False,
            passed_checks=0,
            total_checks=1,
            duration_seconds=round(time.time() - started, 6),
            inputs=case.inputs,
            verifications=[verification],
            error=error,
        )

    def _save_report(self, report: EvalReport) -> None:
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        json_path = self.reports_dir / f"{report.eval_id}.json"
        json_path.write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )
        md_path = self.reports_dir / f"{report.eval_id}.md"
        md_path.write_text(render_report_markdown(report), encoding="utf-8")


def render_report_markdown(report: EvalReport) -> str:
    icon = "PASS" if report.passed else "FAIL"
    lines = [
        f"# Eval {report.eval_id}: {icon}",
        "",
        f"- Skill: `{report.skill_id}` v{report.skill_version}",
        f"- Case: `{report.case_id}`",
        f"- Status: `{report.status}`",
        f"- Checks: {report.passed_checks}/{report.total_checks}",
        f"- Duration: {report.duration_seconds}s",
    ]

    if report.run_id:
        lines.append(f"- Run: `{report.run_id}`")
        lines.append(f"- Trace: `{report.trace_path}`")
    if report.error:
        lines.append(f"- Error: `{report.error}`")

    lines.extend(["", "## Verifiers", "", "| Verifier | Result | Details |", "|---|---|---|"])
    for item in report.verifications:
        mark = "PASS" if item["passed"] else "FAIL"
        details = str(item["details"]).replace("|", "\\|").replace("\n", " ")
        lines.append(f"| `{item['name']}` | {mark} | {details} |")

    return "\n".join(lines) + "\n"


def find_report(reports_dir: Path, identifier: str) -> tuple[dict[str, Any], Path] | None:
    root = Path(reports_dir)
    if not root.exists():
        return None

    for path in sorted(root.glob("*.json")):
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if report.get("eval_id") == identifier or report.get("run_id") == identifier:
            return report, path
    return None
