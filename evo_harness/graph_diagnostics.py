from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .graph import END, GraphCheckpointStore
from .events import JsonlEventStore


@dataclass
class GraphDiagnosis:
    run_id: str
    graph_id: str | None
    status: str
    failure_type: str
    resumable: bool
    active_node: str | None
    completed_nodes: list[str]
    summary: str
    recommendation: str
    checkpoint_path: str
    trace_path: str
    events_scanned: int = 0
    observed_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _classify(
    failure_type: str | None,
    error: str,
    events: list[dict[str, Any]],
) -> str:
    if failure_type:
        return failure_type

    lowered = error.lower()
    if any(event.get("type") == "graph.agent.stopped.max_steps" for event in events):
        return "max_steps"
    if "model did not return a valid json object" in lowered:
        return "llm_invalid_json"
    if "output missing required key" in lowered:
        return "llm_schema_missing_field"
    if "文件不存在" in error:
        return "material_not_found"
    if "路径越界" in error or "只允许写 output 目录" in error:
        return "policy_violation"
    if "template references missing state" in lowered:
        return "missing_template_state"
    if "graph exceeded" in lowered:
        return "graph_loop_limit"
    if "unknown graph inputs" in lowered or "missing required graph input" in lowered:
        return "input_validation"
    if "tool" in lowered and "failed" in lowered:
        return "tool_execution"
    if "模型请求失败" in error:
        return "model_request"
    return "unknown"


def _recommendation(failure_type: str) -> str:
    return {
        "llm_invalid_json": "Resume the failed LLM node; if it repeats, add a JSON repair node.",
        "llm_schema_missing_field": "Resume once; if it repeats, tighten the planner schema/prompt.",
        "llm_schema_type": "Resume once; if it repeats, add output coercion before validation.",
        "material_not_found": "Fix material_path or upload the material into the workspace.",
        "policy_violation": "Correct the path/tool permissions; do not bypass PolicyGate.",
        "missing_template_state": "Fix the node template or ensure the upstream node produced the key.",
        "graph_loop_limit": "Inspect conditional routing or increase max_node_executions deliberately.",
        "input_validation": "Fix graph inputs before resuming.",
        "tool_execution": "Inspect the tool observation and rerun the failed node.",
        "model_request": "Check provider health/key/model routing, then resume.",
        "max_steps": "Increase node max_steps only if traces show legitimate partial progress.",
        "unknown": "Inspect the trace; add a taxonomy rule once the root cause is known.",
    }.get(failure_type, "Inspect the trace; add a taxonomy rule once known.")


def diagnose_graph_run(
    run_id: str,
    checkpoint_store: GraphCheckpointStore,
    event_store: JsonlEventStore,
) -> GraphDiagnosis:
    checkpoint = checkpoint_store.read(run_id)
    if checkpoint is None:
        raise FileNotFoundError(f"graph checkpoint not found: {run_id}")

    trace_path = event_store.root / f"{run_id}.jsonl"
    events: list[dict[str, Any]] = []
    if trace_path.exists():
        events = [
            json.loads(line)
            for line in trace_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    failure_event = next(
        (event for event in reversed(events) if event.get("type") == "graph.failed"),
        None,
    )
    failure_data = failure_event.get("data", {}) if failure_event else {}
    error = str(
        failure_data.get("error")
        or checkpoint.get("error")
        or "No graph.failed event found"
    )
    status = str(checkpoint.get("status", "unknown"))
    active_node = checkpoint.get("active_node")
    completed_nodes = list(checkpoint.get("executed_nodes", []))
    failure_type = _classify(
        failure_data.get("failure_type")
        or checkpoint.get("failure_type"),
        error,
        events,
    )
    resumable = status == "failed" and bool(active_node) and active_node != END

    if status == "completed":
        summary = "Graph completed successfully."
        recommendation = "No action required."
    elif not resumable:
        summary = f"Graph stopped with status={status}; checkpoint is not resumable."
        recommendation = _recommendation(failure_type)
    else:
        summary = (
            f"Graph failed at `{active_node}`; "
            f"{len(completed_nodes)} completed node(s) are preserved."
        )
        recommendation = _recommendation(failure_type)

    return GraphDiagnosis(
        run_id=run_id,
        graph_id=checkpoint.get("graph_id"),
        status=status,
        failure_type=failure_type,
        resumable=resumable,
        active_node=active_node,
        completed_nodes=completed_nodes,
        summary=summary,
        recommendation=recommendation,
        checkpoint_path=str(checkpoint_store.path_for(run_id)),
        trace_path=str(trace_path),
        events_scanned=len(events),
    )


def render_graph_diagnosis(diagnosis: GraphDiagnosis) -> str:
    lines = [
        f"# Graph Diagnosis {diagnosis.run_id}",
        "",
        f"- Graph: `{diagnosis.graph_id}`",
        f"- Status: `{diagnosis.status}`",
        f"- Failure type: `{diagnosis.failure_type}`",
        f"- Resumable: `{diagnosis.resumable}`",
        f"- Active node: `{diagnosis.active_node}`",
        f"- Completed nodes: `{', '.join(diagnosis.completed_nodes) or '<none>'}`",
        f"- Events scanned: `{diagnosis.events_scanned}`",
        "",
        diagnosis.summary,
        "",
        "**Recommendation:** " + diagnosis.recommendation,
        "",
        f"Checkpoint: `{diagnosis.checkpoint_path}`",
        f"Trace: `{diagnosis.trace_path}`",
    ]
    return "\n".join(lines) + "\n"
