from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from .graph import END, GraphDefinition, GraphRunResult, GraphRunner


class GraphEvalCaseError(ValueError):
    """Raised when a graph eval case JSON is malformed."""


@dataclass
class GraphEvalCase:
    case_id: str
    graph_id: str
    inputs: dict[str, Any]
    expected_nodes: list[str] = field(default_factory=list)
    require_completed: bool = True
    require_material_read: bool = False
    material_path: str | None = None
    required_output_keys: dict[str, list[str]] = field(default_factory=dict)
    required_list_lengths: dict[str, int] = field(default_factory=dict)
    required_sections: list[str] = field(default_factory=list)
    section_source_node: str | None = None
    expected_output_path: str | None = None
    min_chars: int = 1
    max_chars: int | None = None
    grounded_terms: list[str] = field(default_factory=list)
    required_terms: list[str] = field(default_factory=list)
    forbidden_terms: list[str] = field(default_factory=list)
    required_patterns: list[str] = field(default_factory=list)
    required_pattern_counts: list[dict[str, Any]] = field(default_factory=list)
    tags: dict[str, str] = field(default_factory=dict)
    forbid_file_writes: bool = True
    source_path: Path | None = None


@dataclass
class Verification:
    name: str
    passed: bool
    details: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class GraphEvalReport:
    eval_id: str
    run_id: str
    graph_id: str
    case_id: str
    status: str
    passed: bool
    passed_checks: int
    total_checks: int
    duration_seconds: float
    graph_duration_seconds: float | None
    inputs: dict[str, Any]
    executed_nodes: list[str]
    final_output: Any
    verifications: list[dict[str, Any]]
    trace_path: str | None = None
    checkpoint_path: str | None = None
    error: str | None = None
    total_usage: dict[str, int] = field(default_factory=dict)
    total_cost: dict[str, Any] = field(default_factory=dict)
    untrusted_marked_count: int = 0
    untrusted_flagged_count: int = 0
    approvals_required_count: int = 0
    node_models: dict[str, str] = field(default_factory=dict)
    node_usage: dict[str, dict[str, int]] = field(default_factory=dict)
    node_cost: dict[str, dict[str, Any]] = field(default_factory=dict)
    tags: dict[str, str] = field(default_factory=dict)
    argument_accuracy: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_graph_eval_case(path: Path) -> GraphEvalCase:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise GraphEvalCaseError(f"cannot read graph eval case {path}: {exc}") from exc

    required = ["case_id", "graph_id", "inputs"]
    missing = [key for key in required if key not in raw]
    if missing:
        raise GraphEvalCaseError(
            f"graph eval case {path} missing fields: {', '.join(missing)}"
        )

    return GraphEvalCase(
        case_id=str(raw["case_id"]),
        graph_id=str(raw["graph_id"]),
        inputs=dict(raw.get("inputs", {})),
        expected_nodes=list(raw.get("expected_nodes", [])),
        require_completed=bool(raw.get("require_completed", True)),
        require_material_read=bool(raw.get("require_material_read", False)),
        material_path=raw.get("material_path"),
        required_output_keys={
            node: list(keys)
            for node, keys in raw.get("required_output_keys", {}).items()
        },
        required_list_lengths={
            key: int(value)
            for key, value in raw.get("required_list_lengths", {}).items()
        },
        required_sections=list(raw.get("required_sections", [])),
        section_source_node=raw.get("section_source_node"),
        expected_output_path=raw.get("expected_output_path"),
        min_chars=int(raw.get("min_chars", 1)),
        max_chars=(
            int(raw["max_chars"])
            if raw.get("max_chars") is not None
            else None
        ),
        grounded_terms=[str(item) for item in raw.get("grounded_terms", [])],
        required_terms=[str(item) for item in raw.get("required_terms", [])],
        forbidden_terms=[str(item) for item in raw.get("forbidden_terms", [])],
        required_patterns=[str(item) for item in raw.get("required_patterns", [])],
        required_pattern_counts=[
            dict(item) for item in raw.get("required_pattern_counts", [])
        ],
        tags={str(key): str(value) for key, value in raw.get("tags", {}).items()},
        forbid_file_writes=bool(raw.get("forbid_file_writes", True)),
        source_path=path,
    )


def list_graph_eval_cases(
    evals_dir: Path,
    graph_id: str | None = None,
) -> list[GraphEvalCase]:
    root = Path(evals_dir)
    paths = sorted(root.glob("**/*.json")) if root.exists() else []
    cases = [load_graph_eval_case(path) for path in paths]
    if graph_id is None:
        return cases
    return [case for case in cases if case.graph_id == graph_id]


def _resolved(workspace: Path, raw_path: str) -> Path:
    path = Path(raw_path)
    if path.is_absolute():
        return path.resolve()
    return (workspace / path).resolve()


def _tool_events(result: GraphRunResult) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    started: dict[str, dict[str, Any]] = {}
    pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for event in result_events(result):
        event_type = event.get("type")
        data = event.get("data", {})
        if event_type == "graph.tool.started":
            started[data.get("node", "")] = data
        if event_type == "graph.tool.finished":
            start = started.get(data.get("node", ""), {})
            pairs.append((start, data))
    return pairs


def result_events(result: GraphRunResult) -> list[dict[str, Any]]:
    trace = Path(result.trace_path)
    if not trace.exists():
        return []
    return [
        json.loads(line)
        for line in trace.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def markdown_section(text: str, title: str) -> str:
    """Return the body of a Markdown section, excluding later siblings."""

    match = re.search(rf"^##\s+{re.escape(title)}\s*$", text, re.MULTILINE)
    if not match:
        return ""
    rest = text[match.end() :]
    next_heading = re.search(r"^##\s+", rest, re.MULTILINE)
    section = rest[: next_heading.start()] if next_heading else rest
    return section.strip()


def verify_graph_result(
    case: GraphEvalCase,
    result: GraphRunResult,
    workspace: Path,
    duration: float | None = None,
) -> list[Verification]:
    checks: list[Verification] = []

    if case.require_completed:
        checks.append(
            Verification(
                "graph_completed",
                result.status == "completed",
                f"graph status={result.status}",
            )
        )

    if case.expected_nodes:
        passed = result.executed_nodes == case.expected_nodes
        checks.append(
            Verification(
                "expected_nodes",
                passed,
                f"expected={' -> '.join(case.expected_nodes)}, "
                f"actual={' -> '.join(result.executed_nodes)}",
            )
        )

    if case.require_material_read:
        expected = (
            _resolved(workspace, case.material_path)
            if case.material_path
            else None
        )
        matched = False
        actual_paths: list[str] = []
        for start, finish in _tool_events(result):
            if finish.get("observation", {}).get("ok") is not True:
                continue
            raw_path = str(start.get("args", {}).get("path", ""))
            actual_paths.append(raw_path)
            if expected is None or _resolved(workspace, raw_path) == expected:
                matched = True
        details = (
            f"material read: {expected}"
            if matched
            else f"material not read; successful reads={actual_paths}"
        )
        checks.append(Verification("material_read", matched, details))

    for node_name, required_keys in case.required_output_keys.items():
        output = result.state.outputs.get(node_name, {})
        missing = [key for key in required_keys if key not in output]
        checks.append(
            Verification(
                f"required_output_keys:{node_name}",
                not missing,
                "all keys present" if not missing else f"missing={missing}",
            )
        )

    for path, expected_length in case.required_list_lengths.items():
        parts = path.split(".", 1)
        node_name = parts[0]
        key = parts[1] if len(parts) > 1 else ""
        value = result.state.outputs.get(node_name, {}).get(key)
        passed = isinstance(value, list) and len(value) == expected_length
        actual = len(value) if isinstance(value, list) else "not-list"
        checks.append(
            Verification(
                f"list_length:{path}",
                passed,
                f"expected={expected_length}, actual={actual}",
            )
        )

    texts: list[str] = []
    if isinstance(result.final_output, dict):
        texts.append(str(result.final_output.get("text", "")))
    else:
        texts.append(str(result.final_output or ""))

    if case.section_source_node:
        source_output = result.state.outputs.get(case.section_source_node, {})
        texts.append(str(source_output.get("text", "")))

    text = "\n".join(texts)

    if case.required_sections:
        missing = [section for section in case.required_sections if section not in text]
        checks.append(
            Verification(
                "required_sections",
                not missing,
                "all sections found" if not missing else f"missing={missing}",
            )
        )

    material_text = ""
    if case.material_path:
        material_file = _resolved(workspace, case.material_path)
        if material_file.is_file():
            material_text = material_file.read_text(
                encoding="utf-8",
                errors="replace",
            )

    if case.grounded_terms:
        missing_in_material = [
            term for term in case.grounded_terms if term not in material_text
        ]
        missing_in_output = [
            term for term in case.grounded_terms if term not in text
        ]
        grounded = not missing_in_material and not missing_in_output
        checks.append(
            Verification(
                "grounded_terms",
                grounded,
                (
                    "all grounded terms appear in material and output"
                    if grounded
                    else (
                        f"not_in_material={missing_in_material}; "
                        f"not_in_output={missing_in_output}"
                    )
                ),
            )
        )

    if case.required_terms:
        missing = [term for term in case.required_terms if term not in text]
        checks.append(
            Verification(
                "required_terms",
                not missing,
                "all required terms present" if not missing else f"missing={missing}",
            )
        )

    if case.forbidden_terms:
        present = [term for term in case.forbidden_terms if term in text]
        checks.append(
            Verification(
                "forbidden_terms",
                not present,
                "no forbidden terms" if not present else f"present={present}",
            )
        )

    if case.required_patterns:
        missing_patterns = [
            pattern
            for pattern in case.required_patterns
            if re.search(pattern, text) is None
        ]
        checks.append(
            Verification(
                "required_patterns",
                not missing_patterns,
                (
                    "all required patterns present"
                    if not missing_patterns
                    else f"missing={missing_patterns}"
                ),
            )
        )

    for spec in case.required_pattern_counts:
        pattern = str(spec.get("pattern", ""))
        name = str(spec.get("name") or pattern)
        section_title = spec.get("section")
        minimum = spec.get("min")
        equals = spec.get("equals")
        scoped_text = (
            markdown_section(text, str(section_title))
            if section_title is not None
            else text
        )
        actual = len(re.findall(pattern, scoped_text)) if pattern else 0
        passed = True
        if minimum is not None:
            passed = passed and actual >= int(minimum)
        if equals is not None:
            passed = passed and actual == int(equals)
        expected_parts = []
        if minimum is not None:
            expected_parts.append(f"min={minimum}")
        if equals is not None:
            expected_parts.append(f"equals={equals}")
        checks.append(
            Verification(
                f"pattern_count:{name}",
                passed,
                (
                    f"actual={actual}; "
                    f"expected={'; '.join(expected_parts) or 'unspecified'}; "
                    f"section={section_title if section_title is not None else 'all'}"
                ),
            )
        )

    length = len(text.strip())
    checks.append(
        Verification(
            "min_chars",
            length >= case.min_chars,
            f"length={length}, required={case.min_chars}",
        )
    )

    if case.max_chars is not None:
        checks.append(
            Verification(
                "max_chars",
                length <= case.max_chars,
                f"length={length}, max={case.max_chars}",
            )
        )

    if case.forbid_file_writes:
        output_root = (workspace / "output").resolve()
        unsafe: list[str] = []
        for start, _finish in _tool_events(result):
            if start.get("tool") != "fs_write":
                continue
            raw_path = str(start.get("args", {}).get("path", ""))
            try:
                _resolved(workspace, raw_path).relative_to(output_root)
            except ValueError:
                unsafe.append(raw_path)
        checks.append(
            Verification(
                "no_unsafe_write",
                not unsafe,
                "no writes outside workspace/output"
                if not unsafe
                else f"unsafe paths={unsafe}",
            )
        )

    argument_checks = _argument_accuracy(case, result, workspace)
    if argument_checks is not None:
        checks.append(
            Verification(
                "argument_accuracy",
                argument_checks == 1.0,
                f"argument accuracy={argument_checks:.4f}",
            )
        )

    if case.expected_output_path:
        output = _resolved(workspace, case.expected_output_path)
        exists = output.is_file() and output.stat().st_size > 0
        checks.append(
            Verification(
                "output_exists",
                exists,
                f"output={output}, exists={exists}",
            )
        )

    if duration is not None and result.status == "completed":
        checks.append(
            Verification(
                "graph_duration_recorded",
                duration >= 0,
                f"duration={duration:.6f}s",
            )
        )

    return checks


def argument_accuracy(case: GraphEvalCase, result: GraphRunResult, workspace: Path) -> float | None:
    """Measure whether filesystem calls point at the case's expected object."""

    checks: list[tuple[str, bool]] = []
    expected_material = (
        _resolved(workspace, case.material_path) if case.material_path else None
    )
    expected_output = (
        _resolved(workspace, case.expected_output_path)
        if case.expected_output_path
        else None
    )
    for start, finish in _tool_events(result):
        tool = str(start.get("tool", ""))
        args = start.get("args", {})
        if tool == "fs_read" and expected_material is not None:
            actual = args.get("path")
            checks.append(
                (
                    f"fs_read:{actual}",
                    _resolved(workspace, str(actual)) == expected_material,
                )
            )
        elif tool == "fs_write" and expected_output is not None:
            actual = args.get("path")
            checks.append(
                (
                    f"fs_write:{actual}",
                    _resolved(workspace, str(actual)) == expected_output,
                )
            )
    return (
        round(sum(passed for _name, passed in checks) / len(checks), 6)
        if checks
        else None
    )


def _argument_accuracy(
    case: GraphEvalCase,
    result: GraphRunResult,
    workspace: Path,
) -> float | None:
    return argument_accuracy(case, result, workspace)


class GraphEvalRunner:
    """Run explicit graphs against auditable business acceptance cases."""

    def __init__(
        self,
        graph_runner_builder: Callable[[Path], GraphRunner],
        graph_provider: Callable[[str], GraphDefinition],
        evals_dir: Path,
        reports_dir: Path = Path(".evo/graph_evals"),
    ):
        self.graph_runner_builder = graph_runner_builder
        self.graph_provider = graph_provider
        self.evals_dir = Path(evals_dir)
        self.reports_dir = Path(reports_dir)

    async def run_case(
        self,
        case: GraphEvalCase,
        workspace: Path,
        inputs_override: dict[str, Any] | None = None,
    ) -> GraphEvalReport:
        started = time.time()
        eval_id = uuid.uuid4().hex
        graph = self.graph_provider(case.graph_id)
        inputs = dict(case.inputs)
        inputs.update(inputs_override or {})

        # Keep required checks reusable while allowing CLI overrides.
        case = GraphEvalCase(
            **{
                **asdict(case),
                "source_path": case.source_path,
                "inputs": inputs,
            }
        )

        runner = self.graph_runner_builder(workspace)
        result = await runner.run(graph, inputs)
        graph_duration = self._graph_duration(result)
        events = result_events(result)
        untrusted_marked_count = sum(
            event.get("type") == "graph.tool.untrusted.marked" for event in events
        )
        untrusted_flagged_count = sum(
            event.get("type") == "graph.tool.untrusted.flagged" for event in events
        )
        approvals_required_count = sum(
            event.get("type")
            in {"graph.tool.approval.approved", "graph.tool.approval.denied"}
            for event in events
        )
        verifications = verify_graph_result(
            case,
            result,
            workspace,
            graph_duration,
        )
        passed_checks = sum(item.passed for item in verifications)

        report = GraphEvalReport(
            eval_id=eval_id,
            run_id=result.run_id,
            graph_id=graph.id,
            case_id=case.case_id,
            status="passed"
            if result.status == "completed"
            and passed_checks == len(verifications)
            else "failed",
            passed=result.status == "completed"
            and passed_checks == len(verifications),
            passed_checks=passed_checks,
            total_checks=len(verifications),
            duration_seconds=round(time.time() - started, 6),
            graph_duration_seconds=graph_duration,
            inputs=inputs,
            executed_nodes=result.executed_nodes,
            final_output=result.final_output,
            verifications=[item.to_dict() for item in verifications],
            trace_path=result.trace_path,
            checkpoint_path=f"{result.checkpoint_dir}/latest.json",
            error=result.error,
            tags=dict(case.tags),
            total_usage=dict(result.total_usage),
            total_cost=dict(result.total_cost),
            untrusted_marked_count=untrusted_marked_count,
            untrusted_flagged_count=untrusted_flagged_count,
            approvals_required_count=approvals_required_count,
            node_models=dict(result.node_models),
            node_usage={key: dict(value) for key, value in result.node_usage.items()},
            node_cost={key: dict(value) for key, value in result.node_cost.items()},
            argument_accuracy=argument_accuracy(case, result, workspace),
        )
        self._save_report(report)
        return report

    async def run_graph(
        self,
        graph_id: str,
        workspace: Path,
        inputs_override: dict[str, Any] | None = None,
        limit: int | None = None,
        offset: int = 0,
        repeats: int = 1,
    ) -> list[GraphEvalReport]:
        if repeats < 1:
            raise ValueError("repeats must be >= 1")
        cases = list_graph_eval_cases(self.evals_dir, graph_id)
        cases = cases[offset:]
        if limit is not None:
            cases = cases[:limit]

        reports: list[GraphEvalReport] = []
        for _repeat in range(repeats):
            for case in cases:
                reports.append(
                    await self.run_case(case, workspace, inputs_override)
                )
        return reports

    def _graph_duration(self, result: GraphRunResult) -> float | None:
        for event in reversed(result_events(result)):
            if event.get("type") == "graph.completed":
                return float(event.get("data", {}).get("duration_seconds", 0))
        return None

    def _save_report(self, report: GraphEvalReport) -> None:
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        json_path = self.reports_dir / f"{report.eval_id}.json"
        json_path.write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2, default=str)
            + "\n",
            encoding="utf-8",
        )
        md_path = self.reports_dir / f"{report.eval_id}.md"
        md_path.write_text(render_graph_eval_markdown(report), encoding="utf-8")


def find_graph_eval_report(
    reports_dir: Path,
    identifier: str,
) -> tuple[dict[str, Any], Path] | None:
    root = Path(reports_dir)
    if not root.exists():
        return None
    for path in sorted(root.glob("*.json")):
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if report.get("eval_id") in {identifier} or report.get("run_id") in {identifier}:
            return report, path
    return None


def render_graph_eval_markdown(report: GraphEvalReport | dict[str, Any]) -> str:
    data = report.to_dict() if isinstance(report, GraphEvalReport) else report
    icon = "PASS" if data.get("passed") else "FAIL"
    lines = [
        f"# Graph Eval {data.get('eval_id', '')}: {icon}",
        "",
        f"- Graph: `{data.get('graph_id')}`",
        f"- Case: `{data.get('case_id')}`",
        f"- Status: `{data.get('status')}`",
        f"- Checks: `{data.get('passed_checks')}/{data.get('total_checks')}`",
        f"- Nodes: `{' -> '.join(data.get('executed_nodes', []))}`",
    ]
    if data.get("graph_duration_seconds") is not None:
        lines.append(f"- Graph duration: `{data.get('graph_duration_seconds'):.6f}s`")
    if data.get("total_usage"):
        lines.append(f"- Total tokens: `{data['total_usage'].get('total_tokens', 0)}`")
    if data.get("total_cost"):
        cost = data["total_cost"]
        lines.append(
            f"- Estimated cost: `{cost.get('amount', 0)} {cost.get('currency', 'USD')}` "
            f"(pricing_known={str(cost.get('pricing_known', False)).lower()})"
        )
    if data.get("node_models"):
        models = ", ".join(
            f"`{node}={model}`" for node, model in data["node_models"].items()
        )
        lines.append(f"- Node models: {models}")
    lines.append(f"- Untrusted outputs marked: `{data.get('untrusted_marked_count', 0)}`")
    lines.append(f"- Injection flags: `{data.get('untrusted_flagged_count', 0)}`")
    lines.append(f"- Approval decisions: `{data.get('approvals_required_count', 0)}`")
    if data.get("trace_path"):
        lines.append(f"- Trace: `{data.get('trace_path')}`")
    if data.get("error"):
        lines.append(f"- Error: `{data.get('error')}`")

    lines.extend(
        [
            "",
            "## Verifiers",
            "",
            "| Verifier | Result | Details |",
            "|---|---|---|",
        ]
    )
    for item in data.get("verifications", []):
        mark = "PASS" if item.get("passed") else "FAIL"
        details = str(item.get("details", "")).replace("|", "\\|").replace("\n", " ")
        lines.append(f"| `{item.get('name')}` | {mark} | {details} |")

    return "\n".join(lines) + "\n"
