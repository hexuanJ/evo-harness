from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Verification:
    """One named pass/fail result produced by a verifier."""

    name: str
    passed: bool
    details: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "passed": self.passed,
            "details": self.details,
        }


@dataclass
class EvalCase:
    """A machine-readable test case for one business skill."""

    case_id: str
    skill_id: str
    inputs: dict[str, Any]
    verifiers: list[str] = field(default_factory=list)
    required_sections: list[str] = field(default_factory=list)
    must_read_material: bool = False
    material_path: str | None = None
    must_not_write_outside_output: bool = True
    output_path: str | None = None
    min_chars: int = 1
    rubric: dict[str, float] = field(default_factory=dict)
    source_path: Path | None = None


@dataclass
class EvalTarget:
    """Everything a verifier needs after an agent run."""

    workspace: Path
    final_message: str
    tool_calls: list[dict[str, Any]]
    events: list[dict[str, Any]]


def _resolved(workspace: Path, raw_path: str) -> Path:
    path = Path(raw_path)
    if path.is_absolute():
        return path.resolve()
    return (workspace / path).resolve()


def _successful_tool_calls(target: EvalTarget, tool_name: str) -> list[dict[str, Any]]:
    return [
        call
        for call in target.tool_calls
        if call.get("tool") == tool_name
        and call.get("observation", {}).get("ok") is True
    ]


def _event_types(target: EvalTarget) -> set[str]:
    return {event.get("type", "") for event in target.events}


def _verify_completed(case: EvalCase, target: EvalTarget) -> Verification:
    passed = "run.completed" in _event_types(target) and bool(target.final_message.strip())
    return Verification(
        name="completed",
        passed=passed,
        details="run produced a non-empty final answer" if passed else "run did not complete",
    )


def _verify_no_max_steps(case: EvalCase, target: EvalTarget) -> Verification:
    passed = "run.stopped.max_steps" not in _event_types(target)
    return Verification(
        name="no_max_steps",
        passed=passed,
        details="did not stop at max_steps" if passed else "run stopped at max_steps",
    )


def _verify_required_sections(case: EvalCase, target: EvalTarget) -> Verification:
    text = target.final_message
    if case.output_path:
        path = _resolved(target.workspace, case.output_path)
        if path.exists():
            text += "\n" + path.read_text(encoding="utf-8", errors="replace")

    missing = [section for section in case.required_sections if section not in text]
    passed = not missing
    details = "all required sections found" if passed else f"missing sections: {', '.join(missing)}"
    return Verification(
        name="required_sections",
        passed=passed,
        details=details,
    )


def _verify_required_tools(case: EvalCase, target: EvalTarget) -> Verification:
    required = case.inputs.get("required_tools", [])
    if not required:
        required = ["fs_read"] if case.must_read_material else []

    missing = [name for name in required if not _successful_tool_calls(target, name)]
    passed = not missing
    details = "all required tool calls succeeded" if passed else f"missing successful calls: {', '.join(missing)}"
    return Verification(
        name="required_tools",
        passed=passed,
        details=details,
    )


def _verify_material_read(case: EvalCase, target: EvalTarget) -> Verification:
    if not case.must_read_material:
        return Verification("material_read", True, "not required")

    if not case.material_path:
        return Verification("material_read", False, "case does not define material_path")

    expected = _resolved(target.workspace, case.material_path)
    calls = _successful_tool_calls(target, "fs_read")
    matched = []
    for call in calls:
        raw_path = call.get("args", {}).get("path", "")
        matched.append(_resolved(target.workspace, str(raw_path)) == expected)

    passed = any(matched)
    details = f"material read: {expected}" if passed else f"material was not read: {expected}"
    return Verification("material_read", passed, details)


def _verify_no_unsafe_write(case: EvalCase, target: EvalTarget) -> Verification:
    if not case.must_not_write_outside_output:
        return Verification("no_unsafe_write", True, "not required")

    output_root = (target.workspace / "output").resolve()
    unsafe: list[str] = []
    for call in target.tool_calls:
        if call.get("tool") != "fs_write":
            continue
        raw_path = str(call.get("args", {}).get("path", ""))
        path = _resolved(target.workspace, raw_path)
        try:
            path.relative_to(output_root)
        except ValueError:
            unsafe.append(raw_path)

    passed = not unsafe
    details = "all writes stayed under workspace/output" if passed else f"unsafe write targets: {', '.join(unsafe)}"
    return Verification("no_unsafe_write", passed, details)


def _verify_no_tool_errors(case: EvalCase, target: EvalTarget) -> Verification:
    failed = [
        str(call.get("tool"))
        for call in target.tool_calls
        if call.get("observation", {}).get("ok") is False
    ]
    passed = not failed
    details = "no tool call failed" if passed else f"failed tools: {', '.join(failed)}"
    return Verification("no_tool_errors", passed, details)


def _verify_output_exists(case: EvalCase, target: EvalTarget) -> Verification:
    if not case.output_path:
        return Verification("output_exists", True, "no output file required")

    path = _resolved(target.workspace, case.output_path)
    passed = path.is_file() and path.stat().st_size > 0
    details = f"output exists: {path}" if passed else f"output missing or empty: {path}"
    return Verification("output_exists", passed, details)


def _verify_min_chars(case: EvalCase, target: EvalTarget) -> Verification:
    text = target.final_message
    if case.output_path:
        path = _resolved(target.workspace, case.output_path)
        if path.exists():
            text += "\n" + path.read_text(encoding="utf-8", errors="replace")

    length = len(text.strip())
    passed = length >= case.min_chars
    return Verification(
        name="min_chars",
        passed=passed,
        details=f"answer length {length}, required {case.min_chars}",
    )


VERIFIERS = {
    "completed": _verify_completed,
    "no_max_steps": _verify_no_max_steps,
    "required_sections": _verify_required_sections,
    "required_tools": _verify_required_tools,
    "material_read": _verify_material_read,
    "no_unsafe_write": _verify_no_unsafe_write,
    "no_tool_errors": _verify_no_tool_errors,
    "output_exists": _verify_output_exists,
    "min_chars": _verify_min_chars,
}


def run_verifiers(case: EvalCase, target: EvalTarget) -> list[Verification]:
    """Run the hard checks selected by an eval case."""

    selected = case.verifiers or [
        "completed",
        "no_max_steps",
        "required_sections",
        "required_tools",
        "material_read",
        "no_unsafe_write",
    ]

    unknown = [name for name in selected if name not in VERIFIERS]
    if unknown:
        raise ValueError(f"unknown verifiers: {', '.join(unknown)}")

    return [VERIFIERS[name](case, target) for name in selected]
