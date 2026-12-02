from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .approvals import ApprovalProvider
from .costs import CostCalculator
from .events import Event, JsonlEventStore
from .executor import ToolExecutor, redact_value
from .guard import ContentGuard, mark_untrusted
from .loop import AgentLoop
from .model import OpenAICompatibleModel
from .policy import Policy
from .router import ModelRouter
from .tools import ToolRegistry
from .graph_verifier import run_verifier_checks


END = "END"


class GraphValidationError(ValueError):
    """Raised when a graph definition or graph state is invalid."""


@dataclass(frozen=True)
class GraphNode:
    name: str
    kind: str
    description: str
    next_node: str = END

    # Tool nodes execute a policy-checked tool directly.
    tool_name: str | None = None
    args_template: dict[str, Any] = field(default_factory=dict)
    output_map: dict[str, str] = field(default_factory=dict)

    # LLM nodes use a scoped AgentLoop.
    system_prompt: str | None = None
    task_template: str | None = None
    allowed_tools: list[str] = field(default_factory=list)
    structured_output: bool = False
    output_schema: dict[str, Any] = field(default_factory=dict)
    model_role: str | None = None
    checks: list[dict[str, Any]] = field(default_factory=list)
    route_output_path: str | None = None
    routes: dict[str, str] = field(default_factory=dict)

    allow_output_write: bool = False
    max_steps: int = 4
    retries: int = 0


@dataclass(frozen=True)
class GraphDefinition:
    id: str
    name: str
    description: str
    scenario: str
    skill_id: str | None
    input_schema: dict[str, Any]
    start: str
    nodes: dict[str, GraphNode]
    max_node_executions: int = 32

    def validate(self) -> None:
        if self.start not in self.nodes:
            raise GraphValidationError(f"start node not found: {self.start}")

        for name, node in self.nodes.items():
            if node.next_node != END and node.next_node not in self.nodes:
                raise GraphValidationError(
                    f"node {name} references unknown next node: {node.next_node}"
                )

            if node.kind not in {"tool", "llm", "verifier"}:
                raise GraphValidationError(f"node {name} has invalid kind: {node.kind}")

            if node.kind == "tool":
                if not node.tool_name:
                    raise GraphValidationError(f"tool node {name} missing tool_name")
                if node.max_steps != 4 or node.retries:
                    # Keep tool-node semantics intentionally small and deterministic.
                    raise GraphValidationError(
                        f"tool node {name} cannot use max_steps/retries"
                    )

            if node.kind == "llm":
                if not node.task_template:
                    raise GraphValidationError(f"llm node {name} missing task_template")
                if node.structured_output and not node.output_schema:
                    raise GraphValidationError(
                        f"structured llm node {name} missing output_schema"
                    )
                if node.model_role is not None and not node.model_role.strip():
                    raise GraphValidationError(f"llm node {name} has empty model_role")
            elif node.model_role is not None:
                raise GraphValidationError(
                    f"non-llm node {name} cannot declare model_role"
                )

            if node.kind == "verifier":
                if not node.checks:
                    raise GraphValidationError(f"verifier node {name} has no checks")
                if not node.route_output_path:
                    raise GraphValidationError(
                        f"verifier node {name} missing route_output_path"
                    )
                if not node.routes:
                    raise GraphValidationError(f"verifier node {name} has no routes")

            if node.routes:
                unknown_routes = [
                    target
                    for target in node.routes.values()
                    if target != END and target not in self.nodes
                ]
                if unknown_routes:
                    raise GraphValidationError(
                        f"node {name} routes to unknown nodes: "
                        f"{', '.join(sorted(unknown_routes))}"
                    )
                if not node.route_output_path:
                    raise GraphValidationError(
                        f"conditional node {name} missing route_output_path"
                    )


@dataclass
class GraphState:
    inputs: dict[str, Any] = field(default_factory=dict)
    outputs: dict[str, dict[str, Any]] = field(default_factory=dict)
    untrusted_paths: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class GraphRunResult:
    run_id: str
    graph_id: str
    status: str
    final_output: Any
    state: GraphState
    executed_nodes: list[str]
    trace_path: str
    checkpoint_dir: str
    error: str | None = None
    failure_type: str | None = None
    resumed: bool = False
    total_usage: dict[str, int] = field(
        default_factory=lambda: {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "model_request_count": 0,
        }
    )
    total_cost: dict[str, Any] = field(default_factory=dict)
    node_models: dict[str, str] = field(default_factory=dict)
    node_usage: dict[str, dict[str, int]] = field(default_factory=dict)
    node_cost: dict[str, dict[str, Any]] = field(default_factory=dict)


class GraphCheckpointStore:
    def __init__(self, root: Path):
        self.root = Path(root)

    def path_for(self, run_id: str) -> Path:
        return self.root / run_id / "latest.json"

    def save(
        self,
        run_id: str,
        graph_id: str,
        status: str,
        active_node: str | None,
        state: GraphState,
        executed_nodes: list[str] | None = None,
    ) -> Path:
        path = self.path_for(run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "run_id": run_id,
            "graph_id": graph_id,
            "status": status,
            "active_node": active_node,
            "saved_at": time.time(),
            "state": state.to_dict(),
            "executed_nodes": executed_nodes
            if executed_nodes is not None
            else list(state.outputs),
        }
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )
        return path

    def read(self, run_id: str) -> dict[str, Any] | None:
        path = self.path_for(run_id)
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))


def validate_against_schema(value: Any, schema: dict[str, Any], node_name: str) -> None:
    if schema.get("type") not in {None, "object"}:
        raise GraphValidationError(f"node {node_name} only supports object schemas")

    if not isinstance(value, dict):
        raise GraphValidationError(f"node {node_name} output must be an object")

    for key in schema.get("required", []):
        if key not in value:
            raise GraphValidationError(
                f"node {node_name} output missing required key: {key}"
            )

    properties = schema.get("properties", {})
    for key, property_schema in properties.items():
        if key not in value:
            continue
        expected_type = property_schema.get("type") if isinstance(property_schema, dict) else property_schema
        actual = value[key]
        valid = {
            "string": lambda item: isinstance(item, str),
            "integer": lambda item: isinstance(item, int)
            and not isinstance(item, bool),
            "number": lambda item: isinstance(item, (int, float))
            and not isinstance(item, bool),
            "boolean": lambda item: isinstance(item, bool),
            "array": lambda item: isinstance(item, list),
            "object": lambda item: isinstance(item, dict),
        }.get(expected_type)
        if valid and not valid(actual):
            raise GraphValidationError(
                f"node {node_name} output key {key} must be {expected_type}"
            )
        if expected_type == "array":
            min_items = property_schema.get("minItems")
            max_items = property_schema.get("maxItems")
            if min_items is not None and len(actual) < int(min_items):
                raise GraphValidationError(
                    f"node {node_name} output key {key} must contain at least "
                    f"{min_items} items"
                )
            if max_items is not None and len(actual) > int(max_items):
                raise GraphValidationError(
                    f"node {node_name} output key {key} must contain at most "
                    f"{max_items} items"
                )
        if expected_type == "string":
            min_length = property_schema.get("minLength")
            if min_length is not None and len(actual) < int(min_length):
                raise GraphValidationError(
                    f"node {node_name} output key {key} must contain at least "
                    f"{min_length} characters"
                )


def extract_json_object(raw: str) -> dict[str, Any]:
    """Extract a JSON object from plain text or a fenced code block."""

    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, flags=re.DOTALL)
    candidates = [fenced.group(1)] if fenced else []

    first = raw.find("{")
    last = raw.rfind("}")
    if first >= 0 and last > first:
        candidates.append(raw[first : last + 1])
    candidates.append(raw)

    for candidate in candidates:
        try:
            value = json.loads(candidate)
            if isinstance(value, dict):
                return value
        except Exception:
            continue

    raise GraphValidationError("model did not return a valid JSON object")


def render_value(value: Any, context: dict[str, Any], node_name: str) -> Any:
    if not isinstance(value, str):
        return value
    try:
        return value.format_map(context)
    except (KeyError, IndexError, ValueError) as exc:
        raise GraphValidationError(
            f"node {node_name} template references missing state: {value}"
        ) from exc


def render_args(
    template: dict[str, Any],
    context: dict[str, Any],
    node_name: str,
) -> dict[str, Any]:
    return {
        key: render_value(value, context, node_name)
        for key, value in template.items()
    }


def get_path(value: Any, path: str) -> Any:
    current = value
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            raise KeyError(path)
        current = current[part]
    return current


class GraphRunner:
    """Execute an explicit, auditable business workflow."""

    def __init__(
        self,
        model: OpenAICompatibleModel,
        registry: ToolRegistry,
        policy: Policy,
        event_store: JsonlEventStore,
        checkpoint_store: GraphCheckpointStore,
        tool_executor: ToolExecutor | None = None,
        approval_provider: ApprovalProvider | None = None,
        cost_calculator: CostCalculator | None = None,
        model_router: ModelRouter | None = None,
        executor_ablations: set[str] | None = None,
    ):
        self.model = model
        self.registry = registry
        self.policy = policy
        self.event_store = event_store
        self.checkpoint_store = checkpoint_store
        # Graph state is consumed by deterministic templates and verifiers, so a
        # graph runner starts with raw tool data. Agent-facing guard framing is
        # enabled in AgentLoop; graph-level untrusted provenance is the next
        # increment after adding source-aware template rendering.
        ablations = set(executor_ablations or [])
        self.tool_executor = tool_executor or ToolExecutor(
            registry,
            approval_provider=approval_provider,
            content_guard=ContentGuard(enabled=False),
            enable_schema_validation="schema_validation" not in ablations,
            enable_timeout="timeout" not in ablations,
            enable_retry="retry" not in ablations,
            enable_content_guard="content_guard" not in ablations,
            enable_circuit_breaker="circuit_breaker" not in ablations,
        )
        self.cost_calculator = cost_calculator or CostCalculator()
        self.model_router = model_router

    def _failure_type(self, error: str | None) -> str | None:
        if not error:
            return None
        lowered = error.lower()
        if "model did not return a valid json object" in lowered:
            return "llm_invalid_json"
        if "output missing required key" in lowered:
            return "llm_schema_missing_field"
        if "must be string" in lowered or "must be array" in lowered:
            return "llm_schema_type"
        if "tool arguments rejected" in lowered:
            return "tool_argument_validation"
        if "tool timed out" in lowered:
            return "tool_timeout"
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
        if "modelrequest" in lowered or "模型请求失败" in error:
            return "model_request"
        return "unknown"

    async def _emit(
        self,
        run_id: str,
        type_: str,
        data: dict[str, Any],
        parent_id: str | None = None,
    ) -> Event:
        event = Event(type=type_, run_id=run_id, data=data, parent_id=parent_id)
        return self.event_store.append(event)

    def _context(
        self,
        inputs: dict[str, Any],
        state: GraphState,
        *,
        guard_untrusted: bool = False,
    ) -> dict[str, Any]:
        context: dict[str, Any] = dict(inputs)
        context["input"] = dict(inputs)
        for node_name, output in state.outputs.items():
            rendered_output = dict(output)
            if guard_untrusted:
                for key, value in rendered_output.items():
                    path = f"{node_name}.{key}"
                    if path in state.untrusted_paths and isinstance(value, str):
                        rendered_output[key] = mark_untrusted(path, value).wrapped
            context[node_name] = rendered_output
        return context

    def _validate_inputs(
        self,
        graph: GraphDefinition,
        inputs: dict[str, Any],
    ) -> None:
        schema = graph.input_schema
        if schema.get("type") not in {None, "object"}:
            raise GraphValidationError("graph input schema must be an object")

        properties = schema.get("properties", {})
        unknown = set(inputs) - set(properties)
        if unknown:
            raise GraphValidationError(
                f"unknown graph inputs: {', '.join(sorted(unknown))}"
            )

        for key in schema.get("required", []):
            if key not in inputs or inputs[key] in (None, ""):
                raise GraphValidationError(f"missing required graph input: {key}")

    def _node_policy(self, node: GraphNode) -> Policy:
        return Policy(
            workspace_root=self.policy.workspace_root,
            http_allow_domains=self.policy.http_allow_domains,
            max_steps=node.max_steps,
            allow_output_write=node.allow_output_write,
            allow_general_write=False,
            require_approval_for=set(self.policy.require_approval_for),
            max_context_chars=self.policy.max_context_chars,
        )

    async def _run_tool_node(
        self,
        run_id: str,
        graph: GraphDefinition,
        node: GraphNode,
        context: dict[str, Any],
        state: GraphState,
    ) -> dict[str, Any]:
        assert node.tool_name is not None
        args = render_args(node.args_template, context, node.name)

        await self._emit(
            run_id,
            "graph.tool.started",
            {
                "node": node.name,
                "tool": node.tool_name,
                "args": redact_value(args),
            },
        )
        execution = await self.tool_executor.execute(
            name=node.tool_name,
            args=args,
            policy=self._node_policy(node),
            execution_context={
                "run_id": run_id,
                "node": node.name,
            },
        )
        result = execution.result
        injection_flags = ContentGuard.inspect(node.tool_name, result)
        untrusted_tool = node.tool_name in {
            "fs_read",
            "http_get",
            "select_evidence",
        }
        # Keep graph state deterministic and raw. Only model-facing rendering
        # wraps these values later through state.untrusted_paths.
        if result.ok and untrusted_tool and node.output_map:
            for key in node.output_map:
                # File locations are harness-controlled metadata; content is the
                # untrusted payload. Paths must stay available for exact checks.
                if node.output_map[key] == "data.path":
                    continue
                path = f"{node.name}.{key}"
                if path not in state.untrusted_paths:
                    state.untrusted_paths.append(path)
        observation = {
            "ok": result.ok,
            "data": result.data,
            "error": result.error,
        }
        await self._emit(
            run_id,
            "graph.tool.finished",
            {
                "node": node.name,
                "tool": node.tool_name,
                "observation": observation,
                "duration_seconds": execution.duration_seconds,
                "attempts": execution.attempts,
                "validation_passed": execution.validation_passed,
                "approval_required": execution.approval_required,
                "untrusted_wrapped": execution.untrusted_wrapped,
                "injection_flags": execution.injection_flags,
                "circuit_state": execution.circuit_state,
                "ablations": execution.ablations,
                "outcome": execution.outcome,
                "idempotency_key": execution.idempotency_key,
                "replayed": execution.replayed,
                "repeated_count": execution.repeated_count,
                "side_effect_level": execution.side_effect_level,
            },
        )
        if execution.circuit_open:
            await self._emit(
                run_id,
                "graph.tool.circuit.open",
                {
                    "node": node.name,
                    "tool": node.tool_name,
                    "state": execution.circuit_state,
                },
            )
        if execution.loop_detected:
            await self._emit(
                run_id,
                "graph.tool.loop_detected",
                {
                    "node": node.name,
                    "tool": node.tool_name,
                    "repeated_count": execution.repeated_count,
                },
            )

        if execution.approval_required and execution.approval_decision:
            await self._emit(
                run_id,
                "graph.tool.approval."
                + ("approved" if execution.approval_decision.approved else "denied"),
                {
                    "node": node.name,
                    "tool": node.tool_name,
                    "approver": execution.approval_decision.approver,
                    "decision_id": execution.approval_decision.decision_id,
                    "reason": execution.approval_decision.reason,
                },
            )
        if execution.untrusted_wrapped:
            await self._emit(
                run_id,
                "graph.tool.untrusted.wrapped",
                {"node": node.name, "tool": node.tool_name},
            )
        if execution.injection_flags:
            await self._emit(
                run_id,
                "graph.tool.untrusted.flagged",
                {
                    "node": node.name,
                    "tool": node.tool_name,
                "flags": execution.injection_flags,
            },
        )
        if injection_flags:
            await self._emit(
                run_id,
                "graph.tool.untrusted.flagged",
                {
                    "node": node.name,
                    "tool": node.tool_name,
                    "flags": injection_flags,
                },
            )
        if result.ok and untrusted_tool and node.output_map:
            guarded_keys = [
                key
                for key, output_path in node.output_map.items()
                if output_path != "data.path"
            ]
            if not guarded_keys:
                return
            await self._emit(
                run_id,
                "graph.tool.untrusted.marked",
                {
                    "node": node.name,
                    "tool": node.tool_name,
                    "state_paths": [
                        f"{node.name}.{key}" for key in guarded_keys
                    ],
                },
            )

        if not result.ok:
            raise RuntimeError(
                f"node {node.name} tool {node.tool_name} failed: {result.error}"
            )

        if node.output_map:
            try:
                return {
                    key: get_path({"data": result.data}, path)
                    for key, path in node.output_map.items()
                }
            except KeyError as exc:
                raise GraphValidationError(
                    f"node {node.name} output path not found: {exc.args[0]}"
                ) from exc

        return {"data": result.data}

    async def _run_llm_node(
        self,
        run_id: str,
        node: GraphNode,
        task: str,
        total_usage: dict[str, int],
        total_cost: dict[str, Any],
        node_models: dict[str, str],
        node_usage: dict[str, dict[str, int]],
        node_cost: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        routed = (
            self.model_router.route(node.model_role)
            if self.model_router
            else None
        )
        model = routed.model if routed else self.model
        agent = AgentLoop(
            model=model,
            registry=self.registry.scoped(node.allowed_tools),
            policy=self._node_policy(node),
            event_store=self.event_store,
            system_prompt=node.system_prompt,
            lifecycle_prefix="graph.agent",
            cost_calculator=self.cost_calculator,
        )

        await self._emit(
            run_id,
            "graph.llm.started",
            {
                "node": node.name,
                "task": task,
                "model_role": routed.role if routed else "default",
                "model": getattr(model, "model", "unknown"),
                "temperature": getattr(model, "temperature", None),
                "routing_source": routed.routing_source if routed else "runtime-default",
            },
        )
        result = await agent.run(task, run_id=run_id)
        raw = result.final_message
        for key in (
            "prompt_tokens",
            "completion_tokens",
            "total_tokens",
            "model_request_count",
        ):
            total_usage[key] += int(result.total_usage.get(key, 0))
        node_usage[node.name] = dict(result.total_usage)
        node_models[node.name] = str(getattr(model, "model", "unknown"))
        if result.total_cost:
            merged = (
                dict(result.total_cost)
                if not total_cost
                else CostCalculator.add_costs(total_cost, result.total_cost)
            )
            # Dictionaries are passed by reference, but rebinding would leave the
            # caller's accumulator empty. Mutate the shared result accumulator.
            total_cost.clear()
            total_cost.update(merged)
        if result.total_cost:
            node_cost[node.name] = dict(result.total_cost)

        if node.structured_output:
            value = extract_json_object(raw)
            validate_against_schema(value, node.output_schema, node.name)
        else:
            value = {"text": raw}

        await self._emit(
            run_id,
            "graph.llm.finished",
            {
                "node": node.name,
                "raw_answer": raw,
                "output": value,
            },
        )
        return value

    async def _run_verifier_node(
        self,
        run_id: str,
        node: GraphNode,
        context: dict[str, Any],
    ) -> dict[str, Any]:
        await self._emit(
            run_id,
            "graph.verifier.started",
            {"node": node.name, "checks": node.checks},
        )
        output = run_verifier_checks(context, node.checks)
        await self._emit(
            run_id,
            "graph.verifier.finished",
            {
                "node": node.name,
                "status": output["status"],
                "results": output["results"],
                "failures": output["failures"],
            },
        )
        return output

    async def run(
        self,
        graph: GraphDefinition,
        inputs: dict[str, Any],
    ) -> GraphRunResult:
        run_id = uuid.uuid4().hex
        state = GraphState(inputs=dict(inputs))
        executed: list[str] = []
        active_node: str | None = graph.start
        started = time.time()

        try:
            inputs = dict(inputs)
            for key, prop in graph.input_schema.get("properties", {}).items():
                if key not in inputs and "default" in prop:
                    inputs[key] = prop["default"]
            state.inputs = inputs

            graph.validate()
            self._validate_inputs(graph, inputs)

            await self._emit(
                run_id,
                "graph.started",
                {
                    "graph_id": graph.id,
                    "name": graph.name,
                    "scenario": graph.scenario,
                    "skill_id": graph.skill_id,
                    "inputs": inputs,
                    "workspace": str(self.policy.workspace_root),
                },
            )
            self.checkpoint_store.save(
                run_id,
                graph.id,
                "running",
                active_node,
                state,
                executed,
            )

            return await self._execute(
                graph=graph,
                run_id=run_id,
                state=state,
                executed=executed,
                active_node=active_node,
                started=started,
                resumed=False,
            )

        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            failure_type = self._failure_type(error)
            checkpoint_executed = [
                node for node in executed if active_node != END and node != active_node
            ] if active_node != END else executed
            self.checkpoint_store.save(
                run_id,
                graph.id,
                "failed",
                active_node,
                state,
                checkpoint_executed,
            )
            await self._emit(
                run_id,
                "graph.failed",
                {
                    "active_node": active_node,
                    "error": error,
                    "executed_nodes": executed,
                    "failure_type": failure_type,
                },
            )
            return GraphRunResult(
                run_id=run_id,
                graph_id=graph.id,
                status="failed",
                final_output=None,
                state=state,
                executed_nodes=executed,
                trace_path=str(self.event_store.root / f"{run_id}.jsonl"),
                checkpoint_dir=str(self.checkpoint_store.root / run_id),
                error=error,
                failure_type=failure_type,
            )

    async def _execute(
        self,
        graph: GraphDefinition,
        run_id: str,
        state: GraphState,
        executed: list[str],
        active_node: str | None,
        started: float,
        resumed: bool,
    ) -> GraphRunResult:
        total_usage: dict[str, int] = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "model_request_count": 0,
        }
        total_cost: dict[str, Any] = {}
        node_models: dict[str, str] = {}
        node_usage: dict[str, dict[str, int]] = {}
        node_cost: dict[str, dict[str, Any]] = {}

        # Resolve every configured role before doing side effects. A typo in a
        # routing file should fail the graph immediately, not at its third node.
        if self.model_router:
            for node in graph.nodes.values():
                if node.kind == "llm":
                    self.model_router.route(node.model_role)
        while active_node and active_node != END:
            if len(executed) >= graph.max_node_executions:
                raise GraphValidationError(
                    f"graph exceeded {graph.max_node_executions} node executions"
                )

            node = graph.nodes[active_node]
            executed.append(node.name)
            context = self._context(state.inputs, state)
            model_context = self._context(
                state.inputs,
                state,
                guard_untrusted=True,
            )
            next_node = node.next_node

            await self._emit(
                run_id,
                "graph.node.started",
                {
                    "node": node.name,
                    "kind": node.kind,
                    "attempt": 1,
                    "next_node": node.next_node,
                    "resumed": resumed,
                },
            )

            attempts = 1 if node.kind == "tool" else node.retries + 1
            last_error: Exception | None = None
            output: dict[str, Any] | None = None

            validation_feedback: str = ""
            for attempt in range(1, attempts + 1):
                if attempt > 1:
                    await self._emit(
                        run_id,
                        "graph.node.retry",
                        {"node": node.name, "attempt": attempt},
                    )
                try:
                    if node.kind == "tool":
                        output = await self._run_tool_node(
                            run_id,
                            graph,
                            node,
                            context,
                            state,
                        )
                    elif node.kind == "verifier":
                        output = await self._run_verifier_node(
                            run_id,
                            node,
                            # Verifiers inspect raw values, not guard envelopes.
                            context,
                        )
                    else:
                        assert node.task_template is not None
                        task = render_value(
                            node.task_template,
                            model_context,
                            node.name,
                        )
                        # Validation feedback loop: append previous error to task
                        # so the model can correct instead of blind retry
                        effective_task = task
                        if validation_feedback:
                            effective_task = (
                                task
                                + f"\n\n--- 上一轮校验失败，请修正后重新输出完整 JSON ---\n"
                                f"校验错误：{validation_feedback}\n"
                                f"请修正上述问题并输出完整 JSON。"
                            )
                        output = await self._run_llm_node(
                            run_id,
                            node,
                            effective_task,
                            total_usage,
                            total_cost,
                            node_models,
                            node_usage,
                            node_cost,
                        )
                    break
                except Exception as exc:
                    last_error = exc
                    # Capture error message for feedback on next attempt
                    if node.kind == "llm":
                        validation_feedback = str(exc)[:500]

            if output is None:
                error = (
                    f"RuntimeError: node {node.name} failed after "
                    f"{attempts} attempt(s): {last_error}"
                )
                failure_type = self._failure_type(error)
                checkpoint_executed = executed[:-1] if executed else []
                self.checkpoint_store.save(
                    run_id,
                    graph.id,
                    "failed",
                    node.name,
                    state,
                    checkpoint_executed,
                )
                await self._emit(
                    run_id,
                    "graph.failed",
                    {
                        "active_node": node.name,
                        "error": error,
                        "executed_nodes": executed,
                        "failure_type": failure_type,
                    },
                )
                return GraphRunResult(
                    run_id=run_id,
                    graph_id=graph.id,
                    status="failed",
                    final_output=None,
                    state=state,
                    executed_nodes=executed,
                    trace_path=str(self.event_store.root / f"{run_id}.jsonl"),
                    checkpoint_dir=str(self.checkpoint_store.root / run_id),
                    error=error,
                    failure_type=failure_type,
                    resumed=resumed,
                    total_usage=total_usage,
                    total_cost=total_cost,
                    node_models=node_models,
                    node_usage=node_usage,
                    node_cost=node_cost,
                )

            if node.structured_output:
                validate_against_schema(output, node.output_schema, node.name)

            state.outputs[node.name] = output

            if node.routes and node.route_output_path:
                current: Any = output
                found = True
                for part in node.route_output_path.split("."):
                    if not isinstance(current, dict) or part not in current:
                        found = False
                        break
                    current = current[part]
                route_value = current if found else None
                next_node = node.routes.get(str(route_value), node.next_node)

            self.checkpoint_store.save(
                run_id,
                graph.id,
                "running",
                next_node,
                state,
                executed,
            )
            await self._emit(
                run_id,
                "graph.node.completed",
                {
                    "node": node.name,
                    "output": output,
                    "next_node": next_node,
                    "checkpoint": str(
                        self.checkpoint_store.path_for(run_id)
                    ),
                },
            )
            active_node = next_node

        final_output = state.outputs.get(executed[-1]) if executed else None
        self.checkpoint_store.save(
            run_id,
            graph.id,
            "completed",
            END,
            state,
            executed,
        )
        await self._emit(
            run_id,
            "graph.completed",
            {
                "duration_seconds": round(time.time() - started, 6),
                "executed_nodes": executed,
                "final_output": final_output,
                "resumed": resumed,
                "total_usage": total_usage,
                "total_cost": total_cost,
                "node_models": node_models,
            },
        )
        return GraphRunResult(
            run_id=run_id,
            graph_id=graph.id,
            status="completed",
            final_output=final_output,
            state=state,
            executed_nodes=executed,
            trace_path=str(self.event_store.root / f"{run_id}.jsonl"),
            checkpoint_dir=str(self.checkpoint_store.root / run_id),
            resumed=resumed,
            total_usage=total_usage,
            total_cost=total_cost,
            node_models=node_models,
            node_usage=node_usage,
            node_cost=node_cost,
        )

    async def resume(
        self,
        graph: GraphDefinition,
        run_id: str,
    ) -> GraphRunResult:
        checkpoint = self.checkpoint_store.read(run_id)
        if checkpoint is None:
            raise GraphValidationError(f"checkpoint not found: {run_id}")
        if checkpoint.get("graph_id") != graph.id:
            raise GraphValidationError(
                f"checkpoint {run_id} belongs to graph "
                f"{checkpoint.get('graph_id')}, not {graph.id}"
            )

        graph.validate()
        raw_state = checkpoint.get("state", {})
        state = GraphState(
            inputs=dict(raw_state.get("inputs", {})),
            outputs=dict(raw_state.get("outputs", {})),
        )
        executed = list(checkpoint.get("executed_nodes", state.outputs))
        active_node = checkpoint.get("active_node")
        status = checkpoint.get("status")

        if status == "completed":
            return GraphRunResult(
                run_id=run_id,
                graph_id=graph.id,
                status="completed",
                final_output=state.outputs.get(executed[-1]) if executed else None,
                state=state,
                executed_nodes=executed,
                trace_path=str(self.event_store.root / f"{run_id}.jsonl"),
                checkpoint_dir=str(self.checkpoint_store.root / run_id),
            )
        if status != "failed" or not active_node or active_node == END:
            raise GraphValidationError(
                f"checkpoint {run_id} is not resumable: status={status}, "
                f"active_node={active_node}"
            )

        await self._emit(
            run_id,
            "graph.resumed",
            {
                "graph_id": graph.id,
                "active_node": active_node,
                "completed_nodes": executed,
                "workspace": str(self.policy.workspace_root),
            },
        )
        self.checkpoint_store.save(
            run_id,
            graph.id,
            "running",
            active_node,
            state,
            executed,
        )
        return await self._execute(
            graph=graph,
            run_id=run_id,
            state=state,
            executed=executed,
            active_node=active_node,
            started=time.time(),
            resumed=True,
        )
