from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from .approvals import ApprovalProvider, ConsoleApprovalProvider
from .benchmarks import (
    HotpotQABenchmark,
    SQuADBenchmark,
    build_hotpot_agent,
    build_hotpot_direct_agent,
    build_hotpot_naive_react_agent,
    build_squad_agent,
    build_squad_direct_agent,
    compare_benchmark_reports,
    load_benchmark_report,
    render_benchmark_markdown,
)
from .config import load_cost_config, load_model_routing_config
from .education import (
    EducationPolicy,
    EducationSessionOrchestrator,
    EducationTurn,
    EvidencePack,
    LearnerMemoryStore,
)
from .education_monitor import EducationOnlineMonitor
from .education_evaluator import extract_graph_feedback, review_education_output
from .education_eval import (
    EducationEpisodeRunner,
    load_episode_spec,
    render_episode_report,
    save_episode_report,
)
from .education_rsi import (
    EducationPolicyCandidate,
    EducationPolicyCandidateStore,
    EducationPolicyReplayRunner,
    EducationRSIReplay,
    EducationGraphStabilityReplay,
    candidate_policy_from,
    compare_policy_replay,
    derive_education_policy_candidate,
    derive_stability_policy_candidate,
    render_education_rsi_candidate,
)
from .education_rubric import TeacherRubricJudge
from .education_simulator import EducationStudentSimulator, LearnerPersona
from .mastery_fidelity import (
    analyze_mastery_fidelity_file,
    load_mastery_cases,
    render_mastery_fidelity_report,
    save_mastery_fidelity_report,
)
from .joint_evolution import (
    analyze_joint_evolution_file,
    render_joint_evolution_report,
    save_joint_evolution_report,
)
from .harness_evolution import (
    analyze_harness_architecture_files,
    analyze_harness_evolution_files,
    render_harness_architecture_report,
    render_harness_evolution_report,
    save_harness_architecture_report,
    save_harness_evolution_report,
)
from .events import JsonlEventStore
from .eval import EvalRunner, find_report, list_eval_cases
from .executor import ToolExecutor
from .graph import GraphCheckpointStore, GraphRunner
from .graph_diagnostics import diagnose_graph_run, render_graph_diagnosis
from .graph_eval import (
    GraphEvalRunner,
    find_graph_eval_report,
    list_graph_eval_cases,
)
from .graph_eval_summary import (
    load_graph_eval_reports,
    render_graph_eval_summary,
    save_graph_eval_summary,
    summarize_graph_eval_reports,
)
from .graphs import get_builtin_graph, list_builtin_graphs
from .loop import AgentLoop
from .mcp import MCPToolBridge, load_mcp_config
from .model import OpenAICompatibleModel
from .policy import default_policy
from .promotion import RoutingPromotionStore
from .rag import (
    BM25RagSearch,
    RagIndex,
    check_rag_freshness,
    ingest_directory,
    rag_search,
)
from .rag_eval import run_rag_eval
from .stability import analyze_stability, render_stability, save_stability_report
from .routing_experiment import (
    RoutingExperiment,
    RoutingVariant,
    render_routing_experiment,
    save_routing_experiment,
)
from .router import ModelRouter
from .rsi import (
    RSIProposalStore,
    RSIRunner,
    propose_patches,
    render_rsi_report,
    save_rsi_report,
)
from .rsi_governance import (
    analyze_governed_architecture_files,
    render_governed_architecture_report,
    save_governed_architecture_report,
)
from .skills import SkillRegistry
from .tools import default_registry


def build_agent(
    workspace: Path,
    *,
    require_approval: list[str] | None = None,
) -> AgentLoop:
    policy = default_policy(workspace)
    if require_approval:
        policy.require_approval_for = set(require_approval)
    registry = default_registry()
    event_store = JsonlEventStore(Path(".evo/runs"))
    model = OpenAICompatibleModel()
    provider: ApprovalProvider | None = (
        ConsoleApprovalProvider() if require_approval else None
    )
    return AgentLoop(
        model=model,
        registry=registry,
        policy=policy,
        event_store=event_store,
        tool_executor=ToolExecutor(registry, approval_provider=provider),
    )


def build_graph_runner(
    workspace: Path,
    *,
    require_approval: list[str] | None = None,
    model_routing: Path | str | None = None,
    cost_config: Path | str | None = None,
    executor_ablations: set[str] | None = None,
) -> GraphRunner:
    policy = default_policy(workspace)
    if require_approval:
        policy.require_approval_for = set(require_approval)
    registry = default_registry()
    event_store = JsonlEventStore(Path(".evo/runs"))
    checkpoint_store = GraphCheckpointStore(Path(".evo/checkpoints"))
    model = OpenAICompatibleModel()
    model_router = (
        ModelRouter(model, load_model_routing_config(model_routing))
        if model_routing
        else None
    )
    cost = load_cost_config(cost_config) if cost_config else None
    provider: ApprovalProvider | None = (
        ConsoleApprovalProvider() if require_approval else None
    )
    return GraphRunner(
        model=model,
        registry=registry,
        policy=policy,
        event_store=event_store,
        checkpoint_store=checkpoint_store,
        approval_provider=provider,
        model_router=model_router,
        cost_calculator=cost,
        executor_ablations=executor_ablations,
    )


def parse_skill_inputs(raw_inputs: list[str] | None) -> dict[str, Any]:
    inputs: dict[str, Any] = {}

    for raw in raw_inputs or []:
        if "=" not in raw:
            raise ValueError(f"invalid --input, expected key=value: {raw}")

        key, value = raw.split("=", 1)
        key = key.strip()
        if not key:
            raise ValueError(f"invalid --input, empty key: {raw}")

        try:
            inputs[key] = json.loads(value)
        except json.JSONDecodeError:
            inputs[key] = value

    return inputs


def active_model_routing_for(
    graph_id: str,
    promotions_root: Path,
    enabled: bool,
) -> Path | str | None:
    if not enabled:
        return None
    return RoutingPromotionStore(promotions_root).active_model_routing_path(graph_id)


def print_routing_status(status, history) -> None:
    if status is None:
        print("No active routing promotion.")
        return
    print(json.dumps(status.to_dict(), ensure_ascii=False, indent=2, default=str))
    print("\n=== History ===")
    print(json.dumps(history, ensure_ascii=False, indent=2, default=str))


def print_run_result(result) -> None:
    print("\n=== Run ID ===")
    print(result.run_id)

    print("\n=== Tool Calls ===")
    print(json.dumps(result.tool_calls, ensure_ascii=False, indent=2, default=str))

    print("\n=== Final Answer ===")
    print(result.final_message)

    print("\n=== Trace ===")
    print(f".evo/runs/{result.run_id}.jsonl")


async def async_run(
    task: str | None,
    workspace: Path,
    skill_id: str | None,
    inputs: dict[str, Any],
    skills_dir: Path,
    require_approval: list[str] | None = None,
    mcp_config_path: Path | None = None,
) -> None:
    agent = build_agent(workspace, require_approval=require_approval)
    mcp_bridge: MCPToolBridge | None = None
    if mcp_config_path is not None:
        if "external" not in set(require_approval or []):
            raise ValueError(
                "MCP tools require --require-approval external so every "
                "remote call passes the explicit approval gate"
            )
        mcp_bridge = MCPToolBridge(load_mcp_config(mcp_config_path))
        await mcp_bridge.start()
        await mcp_bridge.register_into(agent.registry)

    try:
        rendered_task = task
        active_skill = None

        if skill_id is not None:
            skill_registry = SkillRegistry(skills_dir)
            active_skill = skill_registry.get(skill_id)
            skill_task = active_skill.render_task(inputs)

            if task:
                rendered_task = f"{skill_task}\n\nAdditional user instructions:\n{task}"
            else:
                rendered_task = skill_task

        if not rendered_task:
            raise ValueError("a task is required either directly or through --skill")

        result = await agent.run(rendered_task, skill=active_skill)
        print_run_result(result)
    finally:
        if mcp_bridge is not None:
            await mcp_bridge.aclose()


def handle_skills_command(args: argparse.Namespace) -> None:
    registry = SkillRegistry(Path(args.skills_dir))

    if args.skills_command == "list":
        skills = registry.list()
        if not skills:
            print("No skills found.")
            return

        for skill in skills:
            print(f"{skill.id:<32} v{skill.version:<8} {skill.scenario:<12} {skill.name}")

    if args.skills_command == "show":
        skill = registry.get(args.skill_id)
        print(
            json.dumps(
                {
                    "id": skill.id,
                    "version": skill.version,
                    "name": skill.name,
                    "description": skill.description,
                    "scenario": skill.scenario,
                    "required_tools": skill.required_tools,
                    "input_schema": skill.input_schema,
                    "task_template": skill.task_template,
                    "source": str(skill.source_path),
                },
                ensure_ascii=False,
                indent=2,
            )
        )


def print_eval_reports(reports) -> None:
    if not reports:
        print("No eval cases found.")
        return

    passed = sum(1 for report in reports if report.passed)
    print(f"\n=== Eval Summary: {passed}/{len(reports)} passed ===")
    for report in reports:
        state = "PASS" if report.passed else "FAIL"
        print(
            f"{state}  {report.case_id:<20} "
            f"checks={report.passed_checks}/{report.total_checks}  "
            f"eval={report.eval_id}  run={report.run_id}"
        )

    failed = [report for report in reports if not report.passed]
    if failed:
        print("\n=== Failures ===")
        for report in failed:
            print(f"\n[{report.case_id}]")
            for item in report.verifications:
                if not item["passed"]:
                    print(f"- {item['name']}: {item['details']}")


async def async_eval_run(
    skill_id: str,
    workspace: Path,
    inputs: dict[str, Any],
    skills_dir: Path,
    evals_dir: Path,
    limit: int | None,
) -> None:
    runner = EvalRunner(
        agent_builder=build_agent,
        skills_dir=skills_dir,
        evals_dir=evals_dir,
    )
    cases = list_eval_cases(evals_dir, skill_id)
    if not cases:
        raise ValueError(f"no eval cases found for skill: {skill_id}")

    reports = await runner.run_skill(
        skill_id,
        workspace,
        inputs_override=inputs,
        limit=limit,
    )
    print_eval_reports(reports)


def print_benchmark_report(report: dict[str, Any], report_path: Path) -> None:
    summary = report.get("summary", {})
    print("\n=== Benchmark Summary ===")
    print(f"Benchmark ID: {report.get('benchmark_id')}")
    print(f"Mode: {report.get('mode')}")
    print(f"Model: {report.get('model')}")
    print(f"Count: {summary.get('count', 0)}")
    print(f"EM: {summary.get('em', 0):.4f}")
    print(f"F1: {summary.get('f1', 0):.4f}")
    print(f"Completion: {summary.get('completed_rate', 0):.4f}")
    print(f"Context read: {summary.get('context_read_rate', 0):.4f}")
    print(f"Evidence selected: {summary.get('evidence_select_rate', 0):.4f}")
    print(f"Valid answer format: {summary.get('answer_format_rate', 0):.4f}")
    print(f"Errors: {summary.get('error_count', 0)}")
    print(f"Max-step failures: {summary.get('max_steps_count', 0)}")
    print(f"JSON report: {report_path}")
    print(f"Markdown report: {report_path.with_suffix('.md')}")


async def async_benchmark_hotpotqa(
    dataset_path: Path,
    benchmark_root: Path,
    mode: str,
    limit: int | None,
    offset: int,
    level: str | None,
    question_type: str | None,
    balanced: bool,
    max_steps: int,
    reports_dir: Path,
) -> None:
    benchmark = HotpotQABenchmark(
        agent_builder=lambda workspace: build_hotpot_agent(workspace, max_steps),
        direct_agent_builder=build_hotpot_direct_agent(max_steps),
        naive_react_agent_builder=lambda workspace: build_hotpot_naive_react_agent(
            workspace,
            max_steps,
        ),
        reports_dir=reports_dir,
        max_steps=max_steps,
    )
    report = await benchmark.run(
        dataset_path=dataset_path,
        benchmark_root=benchmark_root,
        mode=mode,
        limit=limit,
        offset=offset,
        level=level,
        question_type=question_type,
        balanced=balanced,
    )
    path = reports_dir / f"{report.benchmark_id}.json"
    print_benchmark_report(report.to_dict(), path)


async def async_benchmark_squad(
    dataset_path: Path,
    benchmark_root: Path,
    mode: str,
    limit: int | None,
    offset: int,
    order: str,
    max_steps: int,
    reports_dir: Path,
) -> None:
    benchmark = SQuADBenchmark(
        agent_builder=lambda workspace: build_squad_agent(workspace, max_steps),
        direct_agent_builder=build_squad_direct_agent(max_steps),
        reports_dir=reports_dir,
        max_steps=max_steps,
    )
    report = await benchmark.run(
        dataset_path=dataset_path,
        benchmark_root=benchmark_root,
        mode=mode,
        limit=limit,
        offset=offset,
        order=order,
    )
    path = reports_dir / f"{report.benchmark_id}.json"
    print_benchmark_report(report.to_dict(), path)


def print_graph_result(result) -> None:
    print("\n=== Graph Run ===")
    print(f"Graph: {result.graph_id}")
    print(f"Status: {result.status}")
    print(f"Run ID: {result.run_id}")
    print(f"Nodes: {' -> '.join(result.executed_nodes)}")
    print(f"Trace: {result.trace_path}")
    print(f"Checkpoint: {result.checkpoint_dir}/latest.json")

    if result.error:
        print(f"Error: {result.error}")

    print("\n=== Final Output ===")
    if isinstance(result.final_output, dict):
        text = result.final_output.get("text")
        if text:
            print(text)
        else:
            print(json.dumps(result.final_output, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(result.final_output, ensure_ascii=False, indent=2, default=str))


async def async_graph_run(
    graph_id: str,
    inputs: dict[str, Any],
    workspace: Path,
    require_approval: list[str] | None = None,
    model_routing: Path | str | None = None,
    cost_config: Path | str | None = None,
    use_active_routing: bool = False,
    promotions_root: Path | None = None,
) -> None:
    if model_routing is None:
        model_routing = active_model_routing_for(
            graph_id,
            promotions_root or Path(".evo/routing_promotions"),
            use_active_routing,
        )
    graph = get_builtin_graph(graph_id)
    runner = build_graph_runner(
        workspace,
        require_approval=require_approval,
        model_routing=model_routing,
        cost_config=cost_config,
    )
    result = await runner.run(graph, inputs)
    print_graph_result(result)
    if result.status != "completed":
        raise ValueError(result.error or "graph run failed")


async def async_graph_resume(
    run_id: str,
    workspace: Path,
    require_approval: list[str] | None = None,
    model_routing: Path | str | None = None,
    cost_config: Path | str | None = None,
    use_active_routing: bool = False,
    promotions_root: Path | None = None,
) -> None:
    checkpoint_store = GraphCheckpointStore(Path(".evo/checkpoints"))
    checkpoint = checkpoint_store.read(run_id)
    if checkpoint is None:
        raise FileNotFoundError(f"graph checkpoint not found: {run_id}")

    checkpoint_graph_id = str(checkpoint.get("graph_id"))
    if model_routing is None:
        model_routing = active_model_routing_for(
            checkpoint_graph_id,
            promotions_root or Path(".evo/routing_promotions"),
            use_active_routing,
        )

    runner = build_graph_runner(
        workspace,
        require_approval=require_approval,
        model_routing=model_routing,
        cost_config=cost_config,
    )
    graph = get_builtin_graph(str(checkpoint.get("graph_id")))
    result = await runner.resume(graph, run_id)
    print_graph_result(result)
    if result.status != "completed":
        raise ValueError(result.error or "graph resume failed")


def graph_doctor(
    run_id: str,
    workspace: Path,
    save: bool,
) -> None:
    runner = build_graph_runner(workspace)
    diagnosis = diagnose_graph_run(
        run_id,
        runner.checkpoint_store,
        runner.event_store,
    )
    if save:
        root = Path(".evo/graph_diagnostics")
        root.mkdir(parents=True, exist_ok=True)
        path = root / f"{run_id}.json"
        path.write_text(
            json.dumps(diagnosis.to_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        path.with_suffix(".md").write_text(
            render_graph_diagnosis(diagnosis),
            encoding="utf-8",
        )

    print(json.dumps(diagnosis.to_dict(), ensure_ascii=False, indent=2))
    print(f"\n{render_graph_diagnosis(diagnosis)}")
    if save:
        print(f"Saved diagnosis: .evo/graph_diagnostics/{run_id}.json")


def print_graph_eval_reports(reports) -> None:
    if not reports:
        print("No graph eval cases found.")
        return

    passed = sum(1 for report in reports if report.passed)
    print(f"\n=== Graph Eval Summary: {passed}/{len(reports)} passed ===")
    for report in reports:
        state = "PASS" if report.passed else "FAIL"
        print(
            f"{state}  {report.case_id:<28} "
            f"checks={report.passed_checks}/{report.total_checks}  "
            f"eval={report.eval_id}  run={report.run_id}"
        )

    failed = [report for report in reports if not report.passed]
    if failed:
        print("\n=== Failures ===")
        for report in failed:
            print(f"\n[{report.case_id}]")
            for item in report.verifications:
                if not item["passed"]:
                    print(f"- {item['name']}: {item['details']}")


async def async_graph_eval_run(
    graph_id: str,
    workspace: Path,
    inputs: dict[str, Any],
    evals_dir: Path,
    reports_dir: Path,
    limit: int | None,
    offset: int = 0,
    model_routing: Path | str | None = None,
    cost_config: Path | str | None = None,
    use_active_routing: bool = False,
    promotions_root: Path | None = None,
    executor_ablations: set[str] | None = None,
    repeats: int = 1,
) -> None:
    invalid_ablations = set(executor_ablations or {}) - {
        "schema_validation",
        "timeout",
        "retry",
        "content_guard",
        "circuit_breaker",
    }
    if invalid_ablations:
        raise ValueError(f"unknown executor ablations: {sorted(invalid_ablations)}")
    if model_routing is None:
        model_routing = active_model_routing_for(
            graph_id,
            promotions_root or Path(".evo/routing_promotions"),
            use_active_routing,
        )
    cases = list_graph_eval_cases(evals_dir, graph_id)
    cases = cases[offset:]
    if not cases:
        raise ValueError(f"no graph eval cases found for graph: {graph_id}")

    runner = GraphEvalRunner(
        graph_runner_builder=lambda workspace: build_graph_runner(
            workspace,
            require_approval=None,
            model_routing=model_routing,
            cost_config=cost_config,
            executor_ablations=executor_ablations,
        ),
        graph_provider=get_builtin_graph,
        evals_dir=evals_dir,
        reports_dir=reports_dir,
    )
    reports = await runner.run_graph(
        graph_id,
        workspace,
        inputs_override=inputs,
        limit=limit,
        offset=offset,
        repeats=repeats,
    )
    print_graph_eval_reports(reports)


def graph_eval_summary(
    graph_id: str | None,
    reports_dir: Path,
    save: bool,
) -> None:
    reports = load_graph_eval_reports(reports_dir, graph_id)
    if not reports:
        raise ValueError(f"no graph eval reports found in: {reports_dir}")

    summary = summarize_graph_eval_reports(
        reports,
        graph_id=graph_id,
        reports_dir=reports_dir,
    )
    if save:
        output_root = Path(".evo/graph_eval_summaries")
        json_path, md_path = save_graph_eval_summary(summary, output_root)
    else:
        json_path = Path("<stdout>")
        md_path = Path("<stdout>")

    print(json.dumps(summary.to_dict(), ensure_ascii=False, indent=2, default=str))
    print(f"\n{render_graph_eval_summary(summary)}")
    if save:
        print(f"JSON summary: {json_path}")
        print(f"Markdown summary: {md_path}")


def graph_eval_stability(
    reports_dir: Path,
    k: int | None,
    save: bool,
) -> None:
    report = analyze_stability(reports_dir=reports_dir, k=k)
    if save:
        output_root = Path(".evo/graph_eval_stability")
        json_path, md_path = save_stability_report(report, output_root)
    else:
        json_path = Path("<stdout>")
        md_path = Path("<stdout>")
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    print(f"\n{render_stability(report)}")
    if save:
        print(f"JSON report: {json_path}")
        print(f"Markdown report: {md_path}")


def mastery_fidelity_benchmark(
    cases_path: Path,
    report_root: Path,
    save: bool,
) -> None:
    report = analyze_mastery_fidelity_file(cases_path)
    if save:
        json_path, md_path = save_mastery_fidelity_report(report, report_root)
    else:
        json_path = Path("<stdout>")
        md_path = Path("<stdout>")
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2, default=str))
    print(f"\n{render_mastery_fidelity_report(report)}")
    if save:
        print(f"JSON report: {json_path}")
        print(f"Markdown report: {md_path}")


def joint_pair_evolution_benchmark(
    cases_path: Path,
    report_root: Path,
    save: bool,
) -> None:
    report = analyze_joint_evolution_file(cases_path)
    if save:
        json_path, md_path = save_joint_evolution_report(report, report_root)
    else:
        json_path = Path("<stdout>")
        md_path = Path("<stdout>")
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2, default=str))
    print(f"\n{render_joint_evolution_report(report)}")
    if save:
        print(f"JSON report: {json_path}")
        print(f"Markdown report: {md_path}")


def harness_architecture_benchmark(
    education_cases_path: Path,
    contract_cases_path: Path,
    report_root: Path,
    save: bool,
) -> None:
    report = analyze_harness_architecture_files(
        education_cases_path,
        contract_cases_path,
    )
    if save:
        json_path, md_path = save_harness_architecture_report(report, report_root)
    else:
        json_path = Path("<stdout>")
        md_path = Path("<stdout>")
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2, default=str))
    print(f"\n{render_harness_architecture_report(report)}")
    if save:
        print(f"JSON report: {json_path}")
        print(f"Markdown report: {md_path}")


def harness_architecture_evolution(
    education_cases_path: Path,
    train_contract_path: Path,
    holdout_contract_path: Path,
    rounds: int,
    population_size: int,
    train_ratio: float,
    report_root: Path,
    save: bool,
) -> None:
    report = analyze_harness_evolution_files(
        education_cases_path,
        train_contract_path,
        holdout_contract_path,
        rounds=rounds,
        population_size=population_size,
        train_ratio=train_ratio,
    )
    if save:
        json_path, md_path = save_harness_evolution_report(report, report_root)
    else:
        json_path = Path("<stdout>")
        md_path = Path("<stdout>")
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2, default=str))
    print(f"\n{render_harness_evolution_report(report)}")
    if save:
        print(f"JSON report: {json_path}")
        print(f"Markdown report: {md_path}")


def governed_rsi_benchmark(
    education_cases_path: Path,
    train_contract_path: Path,
    holdout_contract_path: Path,
    rounds: int,
    population_size: int,
    split_ratio: float,
    improvement_margin: float,
    tolerance: float,
    report_root: Path,
    save: bool,
) -> None:
    report = analyze_governed_architecture_files(
        education_cases_path,
        train_contract_path,
        holdout_contract_path,
        rounds=rounds,
        population_size=population_size,
        split_ratio=split_ratio,
        improvement_margin=improvement_margin,
        tolerance=tolerance,
    )
    if save:
        json_path, md_path = save_governed_architecture_report(report, report_root)
    else:
        json_path = Path("<stdout>")
        md_path = Path("<stdout>")
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2, default=str))
    print(f"\n{render_governed_architecture_report(report)}")
    if save:
        print(f"JSON report: {json_path}")
        print(f"Markdown report: {md_path}")


async def async_graph_routing_experiment(
    graph_id: str,
    workspace: Path,
    evals_dir: Path,
    reports_dir: Path,
    experiment_root: Path,
    baseline_name: str,
    candidate_name: str,
    baseline_model_routing: Path | str | None,
    candidate_model_routing: Path | str | None,
    baseline_cost_config: Path | str | None,
    candidate_cost_config: Path | str | None,
    limit: int | None,
) -> None:
    cases = list_graph_eval_cases(evals_dir, graph_id)
    if not cases:
        raise ValueError(f"no graph eval cases found for graph: {graph_id}")

    variants = [
        RoutingVariant(
            name=baseline_name,
            model_routing=baseline_model_routing,
            cost_config=baseline_cost_config,
            description="baseline routing arm",
        ),
        RoutingVariant(
            name=candidate_name,
            model_routing=candidate_model_routing,
            cost_config=candidate_cost_config,
            description="candidate routing arm",
        ),
    ]

    def runner_builder(
        case_workspace: Path,
        variant: RoutingVariant,
        variant_reports_dir: Path,
    ):
        return GraphEvalRunner(
            graph_runner_builder=lambda inner_workspace: build_graph_runner(
                inner_workspace,
                model_routing=variant.model_routing,
                cost_config=variant.cost_config,
            ),
            graph_provider=get_builtin_graph,
            evals_dir=evals_dir,
            reports_dir=variant_reports_dir,
        )

    experiment = RoutingExperiment(
        graph_id=graph_id,
        variants=variants,
        eval_cases=cases,
        graph_provider=get_builtin_graph,
        graph_runner_builder=runner_builder,
        source_workspace=workspace,
        experiment_root=experiment_root,
    )
    report = await experiment.run(limit=limit)
    saved_json, saved_md = save_routing_experiment(report, reports_dir)

    print(render_routing_experiment(report))
    print(f"JSON report: {saved_json}")
    print(f"Markdown report: {saved_md}")


def routing_promotion_status(
    graph_id: str,
    promotions_root: Path,
) -> None:
    store = RoutingPromotionStore(promotions_root)
    print_routing_status(store.current(graph_id), store.history(graph_id))


def routing_promotion_promote(
    graph_id: str,
    report_path: Path,
    variant: str,
    approver: str,
    reason: str,
    promotions_root: Path,
    confirm: bool,
) -> None:
    store = RoutingPromotionStore(promotions_root)
    active = store.promote(
        graph_id=graph_id,
        report_path=report_path,
        variant=variant,
        approver=approver,
        reason=reason,
        confirm=confirm,
    )
    print("=== Routing Promoted ===")
    print(json.dumps(active.to_dict(), ensure_ascii=False, indent=2, default=str))


def routing_promotion_rollback(
    graph_id: str,
    approver: str,
    reason: str,
    promotions_root: Path,
    confirm: bool,
) -> None:
    store = RoutingPromotionStore(promotions_root)
    active = store.rollback(
        graph_id=graph_id,
        approver=approver,
        reason=reason,
        confirm=confirm,
    )
    print("=== Routing Rolled Back ===")
    print(json.dumps(active.to_dict(), ensure_ascii=False, indent=2, default=str))


def rag_ingest(
    corpus_dir: Path,
    index_path: Path,
    max_chars: int,
) -> None:
    index, saved_path = ingest_directory(
        corpus_dir,
        index_path=index_path,
        max_chars=max_chars,
    )
    print("=== RAG Index Built ===")
    print(f"Chunks: {len(index.chunks)}")
    print(f"Index: {saved_path}")


def rag_search_cli(
    query: str,
    index_path: Path,
    top_k: int,
    filters_json: str | None,
    evidence_only: bool,
) -> None:
    filters = json.loads(filters_json) if filters_json else {}
    index = RagIndex.load(index_path)
    results = BM25RagSearch(index).search(query, top_k=top_k, filters=filters)
    from .rag import build_evidence_pack

    if evidence_only:
        print(build_evidence_pack(query, results))
        return
    print(json.dumps(results, ensure_ascii=False, indent=2))


def rag_eval_cli(
    *,
    cases_path: Path,
    index_path: Path,
    top_k: int,
    min_chunk_recall: float,
    min_term_recall: float,
    query_expansion: bool,
    reports_dir: Path,
) -> None:
    report = run_rag_eval(
        index_path=index_path,
        cases_path=cases_path,
        top_k=top_k,
        min_chunk_recall=min_chunk_recall,
        min_term_recall=min_term_recall,
        use_query_expansion=query_expansion,
    )
    reports_dir.mkdir(parents=True, exist_ok=True)
    output_path = reports_dir / f"rag-eval-{report.report_id}.json"
    output_path.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    print(f"Report: {output_path}")


def rag_freshness_cli(
    *,
    corpus_dir: Path,
    index_path: Path,
) -> None:
    report = check_rag_freshness(
        index_path=index_path,
        corpus_dir=corpus_dir,
    )
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))


def load_report_patterns(patterns: list[str]) -> list[dict[str, Any]]:
    import glob

    rows: list[dict[str, Any]] = []
    seen: set[Path] = set()
    for pattern in patterns:
        for raw_path in sorted(glob.glob(pattern)):
            path = Path(raw_path).resolve()
            if path in seen:
                continue
            seen.add(path)
            value = json.loads(path.read_text(encoding="utf-8"))
            if "case_id" in value:
                rows.append(value)
    if not rows:
        raise ValueError(f"no graph eval reports matched: {patterns}")
    return rows


def rsi_propose(
    report_patterns: list[str],
    promotions_root: Path,
) -> None:
    rows = load_report_patterns(report_patterns)
    proposals = propose_patches(rows)
    store = RSIProposalStore(promotions_root)
    store.append_proposals(proposals)
    print(f"=== RSI Proposals: {len(proposals)} ===")
    print(json.dumps([item.to_dict() for item in proposals], ensure_ascii=False, indent=2))


async def async_rsi_run(
    *,
    graph_id: str,
    workspace: Path,
    evals_dir: Path,
    report_patterns: list[str],
    experiment_root: Path,
    promotions_root: Path,
    model_routing: Path | str | None,
    cost_config: Path | str | None,
) -> None:
    cases = list_graph_eval_cases(evals_dir, graph_id)
    baseline_rows = load_report_patterns(report_patterns)
    runner = GraphEvalRunner(
        graph_runner_builder=lambda case_workspace: build_graph_runner(
            case_workspace,
            model_routing=model_routing,
            cost_config=cost_config,
        ),
        graph_provider=get_builtin_graph,
        evals_dir=evals_dir,
        reports_dir=experiment_root / "graph_eval_reports",
    )
    rsi_runner = RSIRunner(
        baseline_reports=baseline_rows,
        eval_cases=cases,
        graph_eval_runner=runner,
        source_workspace=workspace,
        experiment_root=experiment_root,
        proposal_store=RSIProposalStore(promotions_root),
    )
    report = await rsi_runner.run()
    saved_json, saved_md = save_rsi_report(report, experiment_root)
    print(render_rsi_report(report))
    print(f"JSON report: {saved_json}")
    print(f"Markdown report: {saved_md}")


def rsi_status(promotions_root: Path) -> None:
    store = RSIProposalStore(promotions_root)
    print("=== Proposals ===")
    print(json.dumps(store.proposals(), ensure_ascii=False, indent=2, default=str))
    print("\n=== Approvals ===")
    print(json.dumps(store.approvals(), ensure_ascii=False, indent=2, default=str))


def rsi_approve(
    proposal_id: str,
    approver: str,
    reason: str,
    promotions_root: Path,
    confirm: bool,
) -> None:
    store = RSIProposalStore(promotions_root)
    proposal, approval = store.approve(
        proposal_id,
        approver=approver,
        reason=reason,
        confirm=confirm,
    )
    print("=== RSI Proposal Approved ===")
    print(json.dumps(proposal, ensure_ascii=False, indent=2, default=str))
    print(json.dumps(approval.to_dict(), ensure_ascii=False, indent=2))


async def async_tutor_turn(
    *,
    learner_id: str,
    text: str,
    concept: str,
    hint_depth: int,
    workspace: Path,
    index_path: Path,
    profile_root: Path,
    monitor_root: Path,
    policy: EducationPolicy,
    execute: bool,
    model_routing: Path | str | None,
    cost_config: Path | str | None,
    teacher_judge: bool = False,
) -> None:
    memory = LearnerMemoryStore(profile_root)
    orchestrator = EducationSessionOrchestrator(memory=memory, policy=policy)
    turn = EducationTurn(
        learner_id=learner_id,
        text=text,
        concept=concept,
        hint_depth=hint_depth,
    )
    profile = memory.load(learner_id)
    classified = orchestrator.router.classify(
        text,
        current_concept=concept or None,
        known_concepts=profile.recent_concepts + list(profile.mastery),
    )

    evidence = EvidencePack()
    if classified["intent"] == "request_explanation":
        rag_result = await rag_search(
            {
                "index_path": str(index_path.resolve()),
                "query": classified["concept"] or text,
                "top_k": policy.retrieval_top_k,
            },
            default_policy(workspace),
        )
        if rag_result.ok:
            evidence = EvidencePack.from_rag_result(rag_result.data or {})

    plan = orchestrator.plan(turn, evidence=evidence)
    graph_result = None
    feedback: dict[str, Any] | None = None
    output_review = None
    if execute and plan.graph_id:
        graph = get_builtin_graph(plan.graph_id)
        runner = build_graph_runner(
            workspace,
            model_routing=model_routing,
            cost_config=cost_config,
            executor_ablations=executor_ablations,
        )
        graph_result = await runner.run(graph, plan.graph_inputs)
        feedback = extract_graph_feedback(graph_result, workspace=workspace)
        output_review = review_education_output(
            plan=plan,
            final_text=feedback["final_text"],
            required_terms=feedback["required_terms"],
        )

    monitor = EducationOnlineMonitor(monitor_root)
    teacher_review = None
    if teacher_judge and feedback is not None:
        judge = TeacherRubricJudge(
            OpenAICompatibleModel(temperature=0.0),
            Path(monitor_root) / "teacher_judge",
        )
        teacher_review = await judge.review(
            turn=turn,
            plan=plan,
            final_text=feedback["final_text"],
            output_review=output_review,
        )
    score = monitor.score(
        turn,
        plan,
        final_text=feedback.get("final_text", "") if feedback else "",
        grounded_terms=feedback.get("grounded_terms", []) if feedback else [],
        tool_errors=feedback.get("tool_errors", 0) if feedback else 0,
        output_review=output_review,
        teacher_review=teacher_review,
    )

    output = {
        "turn": turn.to_dict(),
        "plan": plan.to_dict(),
        "online_score": score.to_dict(),
        "output_review": output_review.to_dict() if output_review else None,
        "teacher_review": teacher_review.to_dict() if teacher_review else None,
        "profile": memory.load(learner_id).to_dict(),
        "graph_result": None
        if graph_result is None
        else {
            "run_id": graph_result.run_id,
            "status": graph_result.status,
            "final_output": graph_result.final_output,
            "executed_nodes": graph_result.executed_nodes,
            "trace_path": graph_result.trace_path,
            "error": graph_result.error,
            "total_usage": graph_result.total_usage,
        },
    }
    print(json.dumps(output, ensure_ascii=False, indent=2, default=str))


def tutor_status(
    *,
    learner_id: str,
    profile_root: Path,
    monitor_root: Path,
) -> None:
    memory = LearnerMemoryStore(profile_root)
    monitor = EducationOnlineMonitor(monitor_root)
    output = {
        "profile": memory.load(learner_id).to_dict(),
        "events": memory.events(learner_id),
        "online_scores": monitor.scores(),
    }
    print(json.dumps(output, ensure_ascii=False, indent=2, default=str))


async def async_tutor_episode_run(
    *,
    spec_path: Path,
    workspace: Path,
    index_path: Path,
    profile_root: Path,
    monitor_root: Path,
    reports_dir: Path,
    policy: EducationPolicy,
    model_routing: Path | str | None,
    cost_config: Path | str | None,
    teacher_judge: bool = False,
) -> None:
    spec = load_episode_spec(spec_path)

    async def graph_executor(graph_id: str, inputs: dict[str, Any]) -> dict[str, Any]:
        graph = get_builtin_graph(graph_id)
        runner = build_graph_runner(
            workspace,
            model_routing=model_routing,
            cost_config=cost_config,
        )
        result = await runner.run(graph, inputs)
        feedback = extract_graph_feedback(result, workspace=workspace)
        final_output = result.final_output
        return {
            "run_id": result.run_id,
            "status": result.status,
            "final_text": feedback["final_text"],
            "final_output": final_output,
            "required_terms": feedback["required_terms"],
            "grounded_terms": feedback["grounded_terms"],
            "tool_errors": feedback["tool_errors"],
            "executed_nodes": result.executed_nodes,
            "total_usage": result.total_usage,
            "error": result.error,
        }

    runner = EducationEpisodeRunner(
        policy=policy,
        workspace=workspace,
        index_path=index_path,
        profile_root=profile_root,
        monitor_root=monitor_root,
        graph_executor=graph_executor,
        teacher_judge=(
            TeacherRubricJudge(
                OpenAICompatibleModel(temperature=0.0),
                Path(monitor_root).resolve() / "teacher_judge",
            )
            if teacher_judge
            else None
        ),
    )
    result = await runner.run(spec)
    saved_json, saved_md = save_episode_report(result, reports_dir)
    print(render_episode_report(result))
    print(f"JSON report: {saved_json}")
    print(f"Markdown report: {saved_md}")


async def async_tutor_simulate(
    *,
    learner_id: str,
    concept: str,
    misconception: str | None,
    grade_band: str,
    goal: str,
    required_terms: list[str],
    workspace: Path,
    index_path: Path,
    profile_root: Path,
    monitor_root: Path,
    reports_dir: Path,
    policy: EducationPolicy,
    execute_graph: bool,
    teacher_judge: bool,
    model_routing: Path | str | None,
    cost_config: Path | str | None,
) -> None:
    if not execute_graph:
        raise ValueError(
            "student simulation evaluates real artifacts; pass --execute-graph"
        )

    async def graph_executor(graph_id: str, inputs: dict[str, Any]) -> dict[str, Any]:
        graph = get_builtin_graph(graph_id)
        runner = build_graph_runner(
            workspace,
            model_routing=model_routing,
            cost_config=cost_config,
        )
        result = await runner.run(graph, inputs)
        feedback = extract_graph_feedback(result, workspace=workspace)
        return {
            "run_id": result.run_id,
            "status": result.status,
            "final_text": feedback["final_text"],
            "final_output": result.final_output,
            "required_terms": feedback["required_terms"],
            "grounded_terms": feedback["grounded_terms"],
            "tool_errors": feedback["tool_errors"],
            "executed_nodes": result.executed_nodes,
            "total_usage": result.total_usage,
            "error": result.error,
        }

    def runner_builder():
        return EducationEpisodeRunner(
            policy=policy,
            workspace=workspace,
            index_path=index_path,
            profile_root=profile_root,
            monitor_root=monitor_root,
            graph_executor=graph_executor,
            shared_state=True,
            teacher_judge=(
                TeacherRubricJudge(
                    OpenAICompatibleModel(temperature=0.0),
                    Path(monitor_root).resolve() / "teacher_judge",
                )
                if teacher_judge
                else None
            ),
        )

    simulator = EducationStudentSimulator(
        runner_builder=runner_builder,
        persona=LearnerPersona(
            learner_id=learner_id,
            concept=concept,
            grade_band=grade_band,
            goal=goal,
            misconception=misconception,
            required_terms=required_terms,
        ),
        report_root=reports_dir,
    )
    report = await simulator.run(teacher_judge=teacher_judge)
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2, default=str))


def load_monitor_scores(monitor_roots: list[Path]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for root in monitor_roots:
        path = root / "online_scores.jsonl"
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    if not rows:
        raise ValueError(f"no online monitor scores found in: {monitor_roots}")
    return rows


def education_rsi_propose(
    *,
    monitor_roots: list[Path],
    store_root: Path,
    baseline_policy_path: Path | None,
    stability_report_path: Path | None = None,
) -> None:
    baseline = EducationPolicy()
    if baseline_policy_path:
        baseline = EducationPolicy.from_dict(
            json.loads(baseline_policy_path.read_text(encoding="utf-8"))
        )
    if stability_report_path:
        report = json.loads(stability_report_path.read_text(encoding="utf-8"))
        candidate = derive_stability_policy_candidate(
            report,
            current_policy=baseline,
            source_label=str(stability_report_path),
        )
    else:
        rows = load_monitor_scores(monitor_roots)
        candidate = derive_education_policy_candidate(
            rows,
            current_policy=baseline,
            source_label=",".join(str(path) for path in monitor_roots),
        )
    if candidate is None:
        print("No safe education policy candidate derived from monitor scores.")
        return
    store = EducationPolicyCandidateStore(store_root)
    store.propose(candidate)
    print(render_education_rsi_candidate(candidate))


async def async_education_rsi_replay(
    *,
    candidate_id: str,
    episode_patterns: list[str],
    workspace: Path,
    index_path: Path,
    experiment_root: Path,
    store_root: Path,
    baseline_policy_path: Path | None,
    repeats: int,
) -> None:
    import glob

    specs: list[Any] = []
    from .education_eval import load_episode_spec

    for pattern in episode_patterns:
        for raw_path in sorted(glob.glob(pattern)):
            specs.append(load_episode_spec(Path(raw_path).resolve()))
    if not specs:
        raise ValueError(f"no episode specs matched: {episode_patterns}")

    store = EducationPolicyCandidateStore(store_root)
    latest = store.latest_candidate(candidate_id)
    if latest is None:
        raise ValueError(f"candidate not found: {candidate_id}")
    baseline_policy = EducationPolicy.from_dict(latest["current_policy"])
    if baseline_policy_path:
        baseline_policy = EducationPolicy.from_dict(
            json.loads(baseline_policy_path.read_text(encoding="utf-8"))
        )
    rsi = EducationRSIReplay(
        monitor_scores=[],
        episode_specs=specs,
        workspace=workspace,
        index_path=index_path,
        experiment_root=experiment_root / candidate_id,
        store=store,
        baseline_policy=baseline_policy,
        repeats=repeats,
    )
    # The candidate was already proposed; bypass proposal generation and replay
    # its exact stored patch.  We do this by constructing a detached candidate
    # and using the store directly.
    candidate = EducationPolicyCandidate(**latest)
    replay_runner = EducationPolicyReplayRunner(
        episode_specs=specs,
        workspace=workspace,
        index_path=index_path,
        reports_root=experiment_root / candidate_id,
        baseline_policy=baseline_policy,
        candidate_policy=candidate_policy_from(candidate),
        repeats=repeats,
    )
    baseline_metrics, candidate_metrics = await replay_runner.replay()
    improvements, regressions, decision = compare_policy_replay(
        baseline_metrics,
        candidate_metrics,
    )
    candidate.status = decision
    candidate.decision = decision
    candidate.baseline_metrics = baseline_metrics
    candidate.candidate_metrics = candidate_metrics
    candidate.improvements = improvements
    candidate.regressions = regressions
    report_path = (
        experiment_root
        / candidate_id
        / "replay_report.json"
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(candidate.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    candidate = store.record_replay(candidate, replay_report_path=report_path)
    print(render_education_rsi_candidate(candidate))


def education_rsi_status(store_root: Path) -> None:
    store = EducationPolicyCandidateStore(store_root)
    output = {
        "candidates": store.candidates(),
        "approvals": store.approvals(),
        "active_policy": json.loads(
            store.active_policy_path.read_text(encoding="utf-8")
        )
        if store.active_policy_path.exists()
        else None,
    }
    print(json.dumps(output, ensure_ascii=False, indent=2, default=str))


async def async_education_rsi_replay_stability(
    *,
    candidate_id: str,
    graph_id: str,
    evals_dir: Path,
    workspace: Path,
    experiment_root: Path,
    store_root: Path,
    repeats: int,
    model_routing: Path | str | None,
    cost_config: Path | str | None,
) -> None:
    store = EducationPolicyCandidateStore(store_root)
    latest = store.latest_candidate(candidate_id)
    if latest is None:
        raise ValueError(f"candidate not found: {candidate_id}")
    candidate = EducationPolicyCandidate(**latest)
    if candidate.current_policy.get("retrieval_top_k") is None:
        raise ValueError("candidate policy is missing retrieval_top_k")
    replay = EducationGraphStabilityReplay(
        candidate=candidate,
        graph_id=graph_id,
        evals_dir=evals_dir,
        workspace=workspace,
        reports_root=experiment_root / candidate_id,
        graph_runner_builder=lambda workspace: build_graph_runner(
            workspace,
            model_routing=model_routing,
            cost_config=cost_config,
        ),
        graph_provider=get_builtin_graph,
        repeats=repeats,
        store=store,
    )
    result = await replay.run()
    print(render_education_rsi_candidate(result))


def education_rsi_approve(
    candidate_id: str,
    approver: str,
    reason: str,
    store_root: Path,
    confirm: bool,
) -> None:
    store = EducationPolicyCandidateStore(store_root)
    proposal, approval = store.approve(
        candidate_id,
        approver=approver,
        reason=reason,
        confirm=confirm,
    )
    print(render_education_rsi_candidate(EducationPolicyCandidate(**proposal)))
    print(json.dumps(approval.to_dict(), ensure_ascii=False, indent=2))


def education_rsi_active_policy(store_root: Path) -> None:
    policy = EducationPolicyCandidateStore(store_root).active_policy()
    print(json.dumps(policy.to_dict(), ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(prog="evo-harness")
    sub = parser.add_subparsers(dest="command", required=True)

    run_parser = sub.add_parser("run", help="Run an agent task")
    run_parser.add_argument(
        "task",
        nargs="?",
        help="Natural language task; optional when --skill supplies a task template",
    )
    run_parser.add_argument(
        "--workspace",
        default="./workspace",
        help="Workspace directory, defaults to ./workspace",
    )
    run_parser.add_argument(
        "--skill",
        help="Skill id to activate, for example edu.explain-concept",
    )
    run_parser.add_argument(
        "--input",
        action="append",
        default=[],
        help="Skill input as key=value; repeatable",
    )
    run_parser.add_argument(
        "--skills-dir",
        default="./skills",
        help="Skills directory, defaults to ./skills",
    )
    run_parser.add_argument(
        "--require-approval",
        action="append",
        default=[],
        help="Require approval for a tool danger level, repeatable: dangerous,network",
    )
    run_parser.add_argument(
        "--mcp-config",
        help=(
            "MCP stdio server config JSON; requires --require-approval external. "
            "Remote tools still pass schema, approval, timeout and trace gates."
        ),
    )

    replay_parser = sub.add_parser("replay", help="Read a JSONL trace")
    replay_parser.add_argument("trace", help="Path to trace JSONL")

    skills_parser = sub.add_parser("skills", help="Inspect registered skills")
    skills_sub = skills_parser.add_subparsers(dest="skills_command", required=True)

    skills_list_parser = skills_sub.add_parser("list", help="List skills")
    skills_list_parser.add_argument(
        "--skills-dir",
        default="./skills",
        help="Skills directory, defaults to ./skills",
    )

    skills_show_parser = skills_sub.add_parser("show", help="Show one skill")
    skills_show_parser.add_argument("skill_id", help="Skill id")
    skills_show_parser.add_argument(
        "--skills-dir",
        default="./skills",
        help="Skills directory, defaults to ./skills",
    )

    eval_parser = sub.add_parser("eval", help="Run or inspect skill evaluations")
    eval_sub = eval_parser.add_subparsers(dest="eval_command", required=True)

    eval_run_parser = eval_sub.add_parser("run", help="Run eval cases for a skill")
    eval_run_parser.add_argument("--skill", required=True, help="Skill id to evaluate")
    eval_run_parser.add_argument(
        "--input",
        action="append",
        default=[],
        help="Override a case input as key=value; repeatable",
    )
    eval_run_parser.add_argument(
        "--workspace",
        default="./workspace",
        help="Workspace directory, defaults to ./workspace",
    )
    eval_run_parser.add_argument(
        "--skills-dir",
        default="./skills",
        help="Skills directory, defaults to ./skills",
    )
    eval_run_parser.add_argument(
        "--evals-dir",
        default="./evals",
        help="Evals directory, defaults to ./evals",
    )
    eval_run_parser.add_argument(
        "--limit",
        type=int,
        help="Run at most N cases, in filename order",
    )

    eval_report_parser = eval_sub.add_parser("report", help="Show one eval report")
    eval_report_parser.add_argument("--run-id", required=True, help="Eval ID or agent run ID")
    eval_report_parser.add_argument(
        "--reports-dir",
        default=".evo/evals",
        help="Eval reports directory, defaults to .evo/evals",
    )

    benchmark_parser = sub.add_parser("benchmark", help="Run public agent benchmarks")
    benchmark_sub = benchmark_parser.add_subparsers(
        dest="benchmark_command", required=True
    )

    hotpot_parser = benchmark_sub.add_parser("hotpotqa", help="Run HotpotQA Distractor")
    hotpot_parser.add_argument(
        "--mode",
        choices=["agent", "direct", "naive_react"],
        default="agent",
        help=(
            "agent uses harness evidence workflow; naive_react uses only generic "
            "ReAct + local files; direct is a no-context baseline"
        ),
    )
    hotpot_parser.add_argument("--limit", type=int, default=5)
    hotpot_parser.add_argument("--offset", type=int, default=0)
    hotpot_parser.add_argument(
        "--level",
        choices=["easy", "medium", "hard"],
        help="Filter by HotpotQA level",
    )
    hotpot_parser.add_argument(
        "--question-type",
        choices=["bridge", "comparison"],
        help="Filter by question type",
    )
    hotpot_parser.add_argument(
        "--balanced",
        action="store_true",
        help="Take the same number of samples from each level",
    )
    hotpot_parser.add_argument(
        "--dataset",
        default="/data/xhjia/agent-harness-lab/datasets/hotpotqa/distractor/validation.parquet",
        help="HotpotQA validation parquet path",
    )
    hotpot_parser.add_argument(
        "--benchmark-root",
        default="/data/xhjia/agent-harness-lab/tmp/evo-harness/hotpotqa",
        help="Directory for isolated benchmark workspaces",
    )
    hotpot_parser.add_argument(
        "--max-steps",
        type=int,
        default=6,
        help="Maximum agent loop steps per benchmark case",
    )
    hotpot_parser.add_argument(
        "--reports-dir",
        default=".evo/benchmarks/hotpotqa",
        help="Benchmark reports directory",
    )

    squad_parser = benchmark_sub.add_parser("squad", help="Run SQuAD validation")
    squad_parser.add_argument(
        "--mode",
        choices=["agent", "direct"],
        default="agent",
        help="agent reads isolated evidence; direct is a no-context baseline",
    )
    squad_parser.add_argument("--limit", type=int, default=30)
    squad_parser.add_argument("--offset", type=int, default=0)
    squad_parser.add_argument(
        "--order",
        choices=["hash", "id"],
        default="hash",
        help="Deterministic sample order; hash gives broader article coverage",
    )
    squad_parser.add_argument(
        "--dataset",
        default="/data/xhjia/agent-harness-lab/datasets/squad/plain_text/validation.parquet",
        help="SQuAD validation parquet path",
    )
    squad_parser.add_argument(
        "--benchmark-root",
        default="/data/xhjia/agent-harness-lab/tmp/evo-harness/squad",
        help="Directory for isolated benchmark workspaces",
    )
    squad_parser.add_argument(
        "--max-steps",
        type=int,
        default=4,
        help="Maximum agent loop steps per benchmark case",
    )
    squad_parser.add_argument(
        "--reports-dir",
        default=".evo/benchmarks/squad",
        help="Benchmark reports directory",
    )

    benchmark_report_parser = benchmark_sub.add_parser(
        "report", help="Show one benchmark report"
    )
    benchmark_report_parser.add_argument("benchmark_id", help="Benchmark report ID")
    benchmark_report_parser.add_argument(
        "--reports-dir",
        default=".evo/benchmarks/hotpotqa",
        help="Benchmark reports directory",
    )

    benchmark_compare_parser = benchmark_sub.add_parser(
        "compare", help="Compare two benchmark reports"
    )
    benchmark_compare_parser.add_argument("baseline", help="Baseline benchmark ID")
    benchmark_compare_parser.add_argument("treatment", help="Treatment benchmark ID")
    benchmark_compare_parser.add_argument(
        "--reports-dir",
        default=".evo/benchmarks/hotpotqa",
        help="Benchmark reports directory",
    )

    rag_parser = sub.add_parser("rag", help="Build and search local material indexes")
    rag_sub = rag_parser.add_subparsers(dest="rag_command", required=True)
    rag_ingest_parser = rag_sub.add_parser(
        "ingest", help="Ingest Markdown/TXT teaching materials into a searchable index"
    )
    rag_ingest_parser.add_argument(
        "--corpus-dir",
        default="./workspace/edu/materials",
    )
    rag_ingest_parser.add_argument(
        "--index-path",
        default="./workspace/.evo/rag_index.json",
    )
    rag_ingest_parser.add_argument(
        "--max-chars",
        type=int,
        default=1200,
    )
    rag_search_parser = rag_sub.add_parser(
        "search",
        help="Search a material index and show citations",
    )
    rag_search_parser.add_argument("query")
    rag_search_parser.add_argument(
        "--index-path",
        default="./workspace/.evo/rag_index.json",
    )
    rag_search_parser.add_argument(
        "--top-k",
        type=int,
        default=4,
    )
    rag_search_parser.add_argument(
        "--filters",
        help="JSON object of exact metadata filters",
    )
    rag_search_parser.add_argument(
        "--evidence-only",
        action="store_true",
    )
    rag_eval_parser = rag_sub.add_parser(
        "eval",
        help="Measure recall@k, MRR and citation metadata validity",
    )
    rag_eval_parser.add_argument(
        "--cases",
        required=True,
        help="JSON array or JSONL retrieval cases",
    )
    rag_eval_parser.add_argument(
        "--index-path",
        default="./workspace/.evo/rag_index.json",
    )
    rag_eval_parser.add_argument("--top-k", type=int, default=5)
    rag_eval_parser.add_argument(
        "--min-chunk-recall",
        type=float,
        default=0.80,
    )
    rag_eval_parser.add_argument(
        "--min-term-recall",
        type=float,
        default=0.80,
    )
    rag_eval_parser.add_argument(
        "--no-query-expansion",
        action="store_true",
    )
    rag_eval_parser.add_argument(
        "--reports-dir",
        default="./.evo/rag_eval",
    )
    rag_freshness_parser = rag_sub.add_parser(
        "freshness",
        help="Detect changed, missing or unindexed corpus files",
    )
    rag_freshness_parser.add_argument(
        "--corpus-dir",
        default="./workspace/edu/materials",
    )
    rag_freshness_parser.add_argument(
        "--index-path",
        default="./workspace/.evo/rag_index.json",
    )

    rsi_parser = sub.add_parser(
        "rsi",
        help="Generate, evaluate and approve safe improvement candidates",
    )
    rsi_sub = rsi_parser.add_subparsers(dest="rsi_command", required=True)
    rsi_propose_parser = rsi_sub.add_parser(
        "propose",
        help="Create candidate focus-term patches from failed eval reports",
    )
    rsi_propose_parser.add_argument(
        "report_patterns",
        nargs="+",
        help="Glob pattern(s) for baseline graph eval JSON reports",
    )
    rsi_propose_parser.add_argument(
        "--store-root",
        default="./.evo/rsi",
    )
    rsi_run_parser = rsi_sub.add_parser(
        "run",
        help="Run isolated candidate evaluations against failed baseline reports",
    )
    rsi_run_parser.add_argument("--graph", required=True)
    rsi_run_parser.add_argument(
        "report_patterns",
        nargs="+",
    )
    rsi_run_parser.add_argument(
        "--workspace",
        default="./workspace",
    )
    rsi_run_parser.add_argument(
        "--evals-dir",
        default="./evals/graphs",
    )
    rsi_run_parser.add_argument(
        "--experiment-root",
        default="./.evo/rsi_experiments",
    )
    rsi_run_parser.add_argument(
        "--store-root",
        default="./.evo/rsi",
    )
    rsi_run_parser.add_argument(
        "--model-routing",
    )
    rsi_run_parser.add_argument(
        "--cost-config",
    )
    rsi_status_parser = rsi_sub.add_parser(
        "status",
        help="Show RSI proposals and approvals",
    )
    rsi_status_parser.add_argument(
        "--store-root",
        default="./.evo/rsi",
    )
    rsi_approve_parser = rsi_sub.add_parser(
        "approve",
        help="Approve a candidate that has passed isolated evaluation",
    )
    rsi_approve_parser.add_argument("proposal_id")
    rsi_approve_parser.add_argument("--approver", required=True)
    rsi_approve_parser.add_argument("--reason", required=True)
    rsi_approve_parser.add_argument(
        "--store-root",
        default="./.evo/rsi",
    )
    rsi_approve_parser.add_argument(
        "--confirm",
        action="store_true",
    )

    mastery_bench_parser = sub.add_parser(
        "mastery-bench",
        help="Run the anti-illusory-mastery direct-answer vs guided-harness benchmark",
    )
    mastery_bench_parser.add_argument(
        "--cases",
        default="./evals/mastery_fidelity/cases-v1.jsonl",
    )
    mastery_bench_parser.add_argument(
        "--report-root",
        default="./.evo/mastery_fidelity",
    )
    mastery_bench_parser.add_argument(
        "--save",
        action="store_true",
        help="Save JSON and Markdown reports",
    )

    joint_bench_parser = sub.add_parser(
        "joint-bench",
        help="Evaluate bounded harness-policy pairs for anti-illusory mastery",
    )
    joint_bench_parser.add_argument(
        "--cases",
        default="./evals/mastery_fidelity/cases-v1.jsonl",
    )
    joint_bench_parser.add_argument(
        "--report-root",
        default="./.evo/joint_evolution",
    )
    joint_bench_parser.add_argument(
        "--save",
        action="store_true",
        help="Save JSON and Markdown reports",
    )

    harness_bench_parser = sub.add_parser(
        "harness-bench",
        help="Evaluate bounded Planning/Action/Memory architecture candidates",
    )
    harness_bench_parser.add_argument(
        "--education-cases",
        default="./evals/mastery_fidelity/cases-v1.jsonl",
    )
    harness_bench_parser.add_argument(
        "--contract-cases",
        default="./evals/harness_evolution/reference_contract_cases-v1.jsonl",
    )
    harness_bench_parser.add_argument(
        "--report-root",
        default="./.evo/harness_architecture",
    )
    harness_bench_parser.add_argument(
        "--save",
        action="store_true",
        help="Save JSON and Markdown reports",
    )

    harness_evolve_parser = sub.add_parser(
        "harness-evolve",
        help="Run train/holdout architecture-only evolution",
    )
    harness_evolve_parser.add_argument(
        "--education-cases",
        default="./evals/mastery_fidelity/cases-v1.jsonl",
    )
    harness_evolve_parser.add_argument(
        "--train-contract-cases",
        default="./evals/harness_evolution/reference_contract_cases-v1.jsonl",
    )
    harness_evolve_parser.add_argument(
        "--holdout-contract-cases",
        default="./evals/harness_evolution/reference_contract_cases-v2-holdout.jsonl",
    )
    harness_evolve_parser.add_argument("--rounds", type=int, default=6)
    harness_evolve_parser.add_argument("--population-size", type=int, default=3)
    harness_evolve_parser.add_argument("--train-ratio", type=float, default=0.67)
    harness_evolve_parser.add_argument(
        "--report-root",
        default="./.evo/harness_evolution",
    )
    harness_evolve_parser.add_argument(
        "--save",
        action="store_true",
        help="Save JSON and Markdown reports",
    )

    governed_rsi_parser = sub.add_parser(
        "governed-rsi",
        help="Run governed harness-only RSI with quality, scope and performance gates",
    )
    governed_rsi_parser.add_argument(
        "--education-cases",
        default="./evals/mastery_fidelity/cases-v1.jsonl",
    )
    governed_rsi_parser.add_argument(
        "--train-contract-cases",
        default="./evals/harness_evolution/reference_contract_cases-v1.jsonl",
    )
    governed_rsi_parser.add_argument(
        "--holdout-contract-cases",
        default="./evals/harness_evolution/reference_contract_cases-v2-holdout.jsonl",
    )
    governed_rsi_parser.add_argument("--rounds", type=int, default=6)
    governed_rsi_parser.add_argument("--population-size", type=int, default=3)
    governed_rsi_parser.add_argument("--split-ratio", type=float, default=0.67)
    governed_rsi_parser.add_argument(
        "--improvement-margin",
        type=float,
        default=0.0,
    )
    governed_rsi_parser.add_argument("--tolerance", type=float, default=0.0)
    governed_rsi_parser.add_argument(
        "--report-root",
        default="./.evo/governed_rsi",
    )
    governed_rsi_parser.add_argument(
        "--save",
        action="store_true",
        help="Save JSON and Markdown reports",
    )

    tutor_parser = sub.add_parser(
        "tutor",
        help="Run one education tutoring turn with memory, RAG and online monitor",
    )
    tutor_sub = tutor_parser.add_subparsers(dest="tutor_command", required=True)
    tutor_turn_parser = tutor_sub.add_parser(
        "turn",
        help="Classify a learner turn, retrieve evidence and build a tutoring plan",
    )
    tutor_turn_parser.add_argument("--learner-id", required=True)
    tutor_turn_parser.add_argument("--text", required=True)
    tutor_turn_parser.add_argument("--concept", default="")
    tutor_turn_parser.add_argument("--hint-depth", type=int, default=0)
    tutor_turn_parser.add_argument("--workspace", default="./workspace")
    tutor_turn_parser.add_argument(
        "--index-path",
        default="./workspace/.evo/rag_index.json",
    )
    tutor_turn_parser.add_argument(
        "--profile-root",
        default="./workspace/.evo/learners",
    )
    tutor_turn_parser.add_argument(
        "--monitor-root",
        default="./workspace/.evo/education_monitor",
    )
    tutor_turn_parser.add_argument(
        "--min-evidence-count",
        type=int,
        default=2,
    )
    tutor_turn_parser.add_argument(
        "--retrieval-top-k",
        type=int,
        default=4,
    )
    tutor_turn_parser.add_argument(
        "--execute",
        action="store_true",
        help="Actually execute the selected education graph",
    )
    tutor_turn_parser.add_argument(
        "--model-routing",
    )
    tutor_turn_parser.add_argument(
        "--cost-config",
    )
    tutor_turn_parser.add_argument(
        "--teacher-judge",
        action="store_true",
        help="Run an auditable teacher-rubric LLM judge after output review",
    )
    tutor_turn_parser.add_argument(
        "--use-active-education-policy",
        action="store_true",
    )
    tutor_turn_parser.add_argument(
        "--education-rsi-root",
        default="./.evo/education_rsi",
    )
    tutor_status_parser = tutor_sub.add_parser(
        "status",
        help="Show learner memory events and online monitor scores",
    )
    tutor_status_parser.add_argument("--learner-id", required=True)
    tutor_status_parser.add_argument(
        "--profile-root",
        default="./workspace/.evo/learners",
    )
    tutor_status_parser.add_argument(
        "--monitor-root",
        default="./workspace/.evo/education_monitor",
    )
    tutor_episode_parser = tutor_sub.add_parser(
        "episode",
        help="Run and score a complete multi-turn education episode",
    )
    tutor_episode_parser.add_argument(
        "--spec",
        required=True,
    )
    tutor_episode_parser.add_argument(
        "--workspace",
        default="./workspace",
    )
    tutor_episode_parser.add_argument(
        "--index-path",
        default="./workspace/.evo/rag_index.json",
    )
    tutor_episode_parser.add_argument(
        "--profile-root",
        default="./workspace/.evo/education_episodes/profiles",
    )
    tutor_episode_parser.add_argument(
        "--monitor-root",
        default="./workspace/.evo/education_episodes/monitor",
    )
    tutor_episode_parser.add_argument(
        "--reports-dir",
        default="./.evo/education_episodes",
    )
    tutor_episode_parser.add_argument(
        "--min-evidence-count",
        type=int,
        default=2,
    )
    tutor_episode_parser.add_argument(
        "--retrieval-top-k",
        type=int,
        default=4,
    )
    tutor_episode_parser.add_argument(
        "--execute-graph",
        action="store_true",
        help="Execute graph turns marked execute_graph=true",
    )
    tutor_episode_parser.add_argument(
        "--model-routing",
    )
    tutor_episode_parser.add_argument(
        "--cost-config",
    )
    tutor_episode_parser.add_argument(
        "--teacher-judge",
        action="store_true",
        help="Run teacher-rubric LLM judge on graph outputs",
    )
    tutor_simulate_parser = tutor_sub.add_parser(
        "simulate",
        help="Run an adaptive synthetic learner through explanation and mastery check",
    )
    tutor_simulate_parser.add_argument("--learner-id", required=True)
    tutor_simulate_parser.add_argument("--concept", required=True)
    tutor_simulate_parser.add_argument("--misconception")
    tutor_simulate_parser.add_argument(
        "--grade-band",
        default="初中生",
    )
    tutor_simulate_parser.add_argument(
        "--goal",
        default="理解并能够自查核心概念",
    )
    tutor_simulate_parser.add_argument(
        "--required-term",
        action="append",
        default=[],
        help="Required evidence term; repeatable",
    )
    tutor_simulate_parser.add_argument(
        "--workspace",
        default="./workspace",
    )
    tutor_simulate_parser.add_argument(
        "--index-path",
        default="./workspace/.evo/rag_index.json",
    )
    tutor_simulate_parser.add_argument(
        "--profile-root",
        default="./workspace/.evo/education_simulations/profiles",
    )
    tutor_simulate_parser.add_argument(
        "--monitor-root",
        default="./workspace/.evo/education_simulations/monitor",
    )
    tutor_simulate_parser.add_argument(
        "--reports-dir",
        default="./.evo/education_simulations",
    )
    tutor_simulate_parser.add_argument(
        "--min-evidence-count",
        type=int,
        default=2,
    )
    tutor_simulate_parser.add_argument(
        "--retrieval-top-k",
        type=int,
        default=4,
    )
    tutor_simulate_parser.add_argument(
        "--execute-graph",
        action="store_true",
        help="Execute the selected explanation or quiz graph",
    )
    tutor_simulate_parser.add_argument(
        "--model-routing",
    )
    tutor_simulate_parser.add_argument(
        "--cost-config",
    )
    tutor_simulate_parser.add_argument(
        "--teacher-judge",
        action="store_true",
        help="Include teacher-rubric review in learner acceptance decisions",
    )
    tutor_simulate_parser.add_argument(
        "--use-active-education-policy",
        action="store_true",
    )
    tutor_simulate_parser.add_argument(
        "--education-rsi-root",
        default="./.evo/education_rsi",
    )
    tutor_episode_parser.add_argument(
        "--use-active-education-policy",
        action="store_true",
    )
    tutor_episode_parser.add_argument(
        "--education-rsi-root",
        default="./.evo/education_rsi",
    )

    education_rsi_parser = sub.add_parser(
        "education-rsi",
        help="Replay and approve education policy improvement candidates",
    )
    education_rsi_sub = education_rsi_parser.add_subparsers(
        dest="education_rsi_command", required=True
    )
    education_rsi_propose_parser = education_rsi_sub.add_parser(
        "propose",
        help="Derive a bounded education policy patch from online monitor flags",
    )
    education_rsi_propose_parser.add_argument(
        "--monitor-root",
        action="append",
        default=["./workspace/.evo/education_monitor"],
    )
    education_rsi_propose_parser.add_argument(
        "--baseline-policy",
    )
    education_rsi_propose_parser.add_argument(
        "--store-root",
        default="./.evo/education_rsi",
    )
    education_rsi_propose_parser.add_argument(
        "--stability-report",
        help="Use a saved pass@k / pass^k report as the candidate signal",
    )
    education_rsi_replay_parser = education_rsi_sub.add_parser(
        "replay",
        help="Replay all matching episodes under baseline and candidate policies",
    )
    education_rsi_replay_parser.add_argument("candidate_id")
    education_rsi_replay_parser.add_argument(
        "episode_patterns",
        nargs="+",
    )
    education_rsi_replay_parser.add_argument(
        "--workspace",
        default="./workspace",
    )
    education_rsi_replay_parser.add_argument(
        "--index-path",
        default="./workspace/.evo/rag_index.json",
    )
    education_rsi_replay_parser.add_argument(
        "--experiment-root",
        default="./.evo/education_rsi_experiments",
    )
    education_rsi_replay_parser.add_argument(
        "--store-root",
        default="./.evo/education_rsi",
    )
    education_rsi_replay_parser.add_argument(
        "--repeats",
        type=int,
        default=1,
        help="Run every episode N times and score pass@k / pass^k",
    )
    education_rsi_replay_parser.add_argument(
        "--baseline-policy",
    )
    education_rsi_replay_stability_parser = education_rsi_sub.add_parser(
        "replay-stability",
        help="Replay a candidate on the same graph cases that produced pass^k",
    )
    education_rsi_replay_stability_parser.add_argument("candidate_id")
    education_rsi_replay_stability_parser.add_argument(
        "--graph",
        required=True,
        help="Graph id; currently must use the bounded retrieval input",
    )
    education_rsi_replay_stability_parser.add_argument(
        "--evals-dir",
        required=True,
        help="Directory containing the same graph eval cases",
    )
    education_rsi_replay_stability_parser.add_argument(
        "--workspace",
        default="./workspace",
    )
    education_rsi_replay_stability_parser.add_argument(
        "--experiment-root",
        default="./.evo/education_rsi_stability_experiments",
    )
    education_rsi_replay_stability_parser.add_argument(
        "--store-root",
        default="./.evo/education_rsi",
    )
    education_rsi_replay_stability_parser.add_argument(
        "--repeats",
        type=int,
        default=5,
    )
    education_rsi_replay_stability_parser.add_argument(
        "--model-routing",
    )
    education_rsi_replay_stability_parser.add_argument(
        "--cost-config",
    )
    education_rsi_status_parser = education_rsi_sub.add_parser(
        "status",
        help="Show candidates, approvals and active education policy",
    )
    education_rsi_status_parser.add_argument(
        "--store-root",
        default="./.evo/education_rsi",
    )
    education_rsi_approve_parser = education_rsi_sub.add_parser(
        "approve",
        help="Approve a non-regressive replayed candidate",
    )
    education_rsi_approve_parser.add_argument("candidate_id")
    education_rsi_approve_parser.add_argument("--approver", required=True)
    education_rsi_approve_parser.add_argument("--reason", required=True)
    education_rsi_approve_parser.add_argument(
        "--store-root",
        default="./.evo/education_rsi",
    )
    education_rsi_approve_parser.add_argument(
        "--confirm",
        action="store_true",
    )
    education_rsi_active_parser = education_rsi_sub.add_parser(
        "active-policy",
        help="Show the active approved education policy",
    )
    education_rsi_active_parser.add_argument(
        "--store-root",
        default="./.evo/education_rsi",
    )

    graph_parser = sub.add_parser("graph", help="Run explicit business graphs")
    graph_sub = graph_parser.add_subparsers(dest="graph_command", required=True)

    graph_list_parser = graph_sub.add_parser("list", help="List built-in graphs")
    graph_show_parser = graph_sub.add_parser("show", help="Show one built-in graph")
    graph_show_parser.add_argument("graph_id", help="Graph id")

    graph_run_parser = graph_sub.add_parser("run", help="Run a built-in graph")
    graph_run_parser.add_argument("--graph", required=True, help="Graph id")
    graph_run_parser.add_argument(
        "--input",
        action="append",
        default=[],
        help="Graph input as key=value; repeatable",
    )
    graph_run_parser.add_argument(
        "--workspace",
        default="./workspace",
        help="Workspace directory, defaults to ./workspace",
    )
    graph_run_parser.add_argument(
        "--require-approval",
        action="append",
        default=[],
        help="Require approval for a tool danger level, repeatable: dangerous,network",
    )
    graph_run_parser.add_argument(
        "--model-routing",
        help="Versioned model routing JSON path",
    )
    graph_run_parser.add_argument(
        "--cost-config",
        help="Versioned cost pricing JSON path",
    )
    graph_run_parser.add_argument(
        "--use-active-routing",
        action="store_true",
        help="Use the human-approved active routing pointer for this graph",
    )
    graph_run_parser.add_argument(
        "--promotions-root",
        default=".evo/routing_promotions",
        help="Routing promotion store root",
    )

    graph_resume_parser = graph_sub.add_parser(
        "resume", help="Resume a failed graph from its checkpoint"
    )
    graph_resume_parser.add_argument("--run-id", required=True, help="Graph run ID")
    graph_resume_parser.add_argument(
        "--workspace",
        default="./workspace",
        help="Workspace directory, defaults to ./workspace",
    )
    graph_resume_parser.add_argument(
        "--require-approval",
        action="append",
        default=[],
        help="Require approval for a tool danger level, repeatable: dangerous,network",
    )
    graph_resume_parser.add_argument(
        "--model-routing",
        help="Versioned model routing JSON path",
    )
    graph_resume_parser.add_argument(
        "--cost-config",
        help="Versioned cost pricing JSON path",
    )
    graph_resume_parser.add_argument(
        "--use-active-routing",
        action="store_true",
        help="Use the active routing pointer recorded in the checkpoint graph",
    )
    graph_resume_parser.add_argument(
        "--promotions-root",
        default=".evo/routing_promotions",
        help="Routing promotion store root",
    )

    graph_doctor_parser = graph_sub.add_parser(
        "doctor", help="Diagnose a graph run and classify its failure"
    )
    graph_doctor_parser.add_argument("--run-id", required=True, help="Graph run ID")
    graph_doctor_parser.add_argument(
        "--workspace",
        default="./workspace",
        help="Workspace directory, defaults to ./workspace",
    )
    graph_doctor_parser.add_argument(
        "--save",
        action="store_true",
        help="Save JSON and Markdown diagnosis under .evo/graph_diagnostics",
    )

    graph_routing_parser = graph_sub.add_parser(
        "routing",
        help="Inspect, promote or roll back graph model routing",
    )
    graph_routing_sub = graph_routing_parser.add_subparsers(
        dest="graph_routing_command", required=True
    )
    routing_status_parser = graph_routing_sub.add_parser(
        "status", help="Show active routing and history"
    )
    routing_status_parser.add_argument("--graph", required=True)
    routing_status_parser.add_argument(
        "--promotions-root",
        default=".evo/routing_promotions",
    )
    routing_promote_parser = graph_routing_sub.add_parser(
        "promote", help="Promote the winning variant of a candidate A/B report"
    )
    routing_promote_parser.add_argument("--graph", required=True)
    routing_promote_parser.add_argument(
        "--report",
        required=True,
        help="Saved routing-ab experiment JSON",
    )
    routing_promote_parser.add_argument(
        "--variant",
        required=True,
        help="Winning variant name from the A/B report",
    )
    routing_promote_parser.add_argument(
        "--approver",
        required=True,
        help="Named human approver recorded in the audit history",
    )
    routing_promote_parser.add_argument(
        "--reason",
        required=True,
        help="Review reason recorded in the audit history",
    )
    routing_promote_parser.add_argument(
        "--promotions-root",
        default=".evo/routing_promotions",
    )
    routing_promote_parser.add_argument(
        "--confirm",
        action="store_true",
        help="Explicitly confirm human-approved promotion",
    )
    routing_rollback_parser = graph_routing_sub.add_parser(
        "rollback", help="Roll back to the previous routing snapshot"
    )
    routing_rollback_parser.add_argument("--graph", required=True)
    routing_rollback_parser.add_argument(
        "--approver",
        required=True,
    )
    routing_rollback_parser.add_argument(
        "--reason",
        required=True,
    )
    routing_rollback_parser.add_argument(
        "--promotions-root",
        default=".evo/routing_promotions",
    )
    routing_rollback_parser.add_argument(
        "--confirm",
        action="store_true",
    )

    graph_eval_parser = graph_sub.add_parser("eval", help="Run graph eval cases")
    graph_eval_sub = graph_eval_parser.add_subparsers(
        dest="graph_eval_command", required=True
    )

    graph_eval_run_parser = graph_eval_sub.add_parser(
        "run", help="Run eval cases for one graph"
    )
    graph_eval_run_parser.add_argument("--graph", required=True, help="Graph id")
    graph_eval_run_parser.add_argument(
        "--input",
        action="append",
        default=[],
        help="Override a case input as key=value; repeatable",
    )
    graph_eval_run_parser.add_argument(
        "--workspace",
        default="./workspace",
        help="Workspace directory, defaults to ./workspace",
    )
    graph_eval_run_parser.add_argument(
        "--evals-dir",
        default="./evals/graphs",
        help="Graph eval cases directory, defaults to ./evals/graphs",
    )
    graph_eval_run_parser.add_argument(
        "--reports-dir",
        default=".evo/graph_evals",
        help="Graph eval reports directory, defaults to .evo/graph_evals",
    )
    graph_eval_run_parser.add_argument(
        "--limit",
        type=int,
        help="Run at most N graph eval cases",
    )
    graph_eval_run_parser.add_argument(
        "--offset",
        type=int,
        default=0,
        help="Skip the first N cases",
    )
    graph_eval_run_parser.add_argument(
        "--model-routing",
        help="Versioned model routing JSON path",
    )
    graph_eval_run_parser.add_argument(
        "--cost-config",
        help="Versioned cost pricing JSON path",
    )
    graph_eval_run_parser.add_argument(
        "--use-active-routing",
        action="store_true",
        help="Use the human-approved active routing pointer for this graph",
    )
    graph_eval_run_parser.add_argument(
        "--promotions-root",
        default=".evo/routing_promotions",
        help="Routing promotion store root",
    )
    graph_eval_run_parser.add_argument(
        "--repeats",
        type=int,
        default=1,
        help="Repeat every case N times for pass@k / pass^k analysis",
    )
    graph_eval_run_parser.add_argument(
        "--ablate",
        action="append",
        default=[],
        help=(
            "Disable one execution mechanism for a single-variable experiment; "
            "repeatable: schema_validation,timeout,retry,content_guard,circuit_breaker"
        ),
    )

    graph_eval_stability_parser = graph_eval_sub.add_parser(
        "stability",
        help="Aggregate repeated graph eval reports into pass@k and pass^k",
    )
    graph_eval_stability_parser.add_argument(
        "--reports-dir",
        default=".evo/graph_evals",
        help="Directory containing graph eval report JSON files",
    )
    graph_eval_stability_parser.add_argument(
        "--k",
        type=int,
        help="Use the first k reports per case; default is the observed minimum",
    )
    graph_eval_stability_parser.add_argument(
        "--save",
        action="store_true",
        help="Save JSON and Markdown stability reports",
    )

    routing_ab_parser = graph_eval_sub.add_parser(
        "routing-ab",
        help="Run paired A/B evals for two routing configurations",
    )
    routing_ab_parser.add_argument("--graph", required=True, help="Graph id")
    routing_ab_parser.add_argument(
        "--workspace",
        default="./workspace",
        help="Source workspace containing read-only eval inputs",
    )
    routing_ab_parser.add_argument(
        "--evals-dir",
        default="./evals/graphs",
        help="Graph eval cases directory",
    )
    routing_ab_parser.add_argument(
        "--reports-dir",
        default=".evo/routing_ab",
        help="Directory for A/B experiment JSON/Markdown reports",
    )
    routing_ab_parser.add_argument(
        "--experiment-root",
        default=".evo/routing_experiments",
        help="Directory for isolated variant workspaces",
    )
    routing_ab_parser.add_argument(
        "--baseline-name",
        default="baseline",
        help="Baseline routing arm name",
    )
    routing_ab_parser.add_argument(
        "--candidate-name",
        default="candidate",
        help="Candidate routing arm name",
    )
    routing_ab_parser.add_argument(
        "--baseline-model-routing",
        help="Baseline model routing JSON; omit for runtime default model",
    )
    routing_ab_parser.add_argument(
        "--candidate-model-routing",
        default="configs/model_routing.example.json",
        help="Candidate model routing JSON",
    )
    routing_ab_parser.add_argument(
        "--baseline-cost-config",
        help="Baseline cost pricing JSON",
    )
    routing_ab_parser.add_argument(
        "--candidate-cost-config",
        help="Candidate cost pricing JSON; omit to compare tokens only",
    )
    routing_ab_parser.add_argument(
        "--limit",
        type=int,
        help="Run at most N eval cases per arm",
    )

    graph_eval_report_parser = graph_eval_sub.add_parser(
        "report", help="Show one graph eval report"
    )
    graph_eval_report_parser.add_argument(
        "--run-id",
        required=True,
        help="Graph eval ID or graph run ID",
    )
    graph_eval_report_parser.add_argument(
        "--reports-dir",
        default=".evo/graph_evals",
        help="Graph eval reports directory",
    )

    graph_eval_summary_parser = graph_eval_sub.add_parser(
        "summary", help="Aggregate existing graph eval reports"
    )
    graph_eval_summary_parser.add_argument(
        "--graph",
        help="Filter by graph id; omit to summarize all graphs",
    )
    graph_eval_summary_parser.add_argument(
        "--reports-dir",
        default=".evo/graph_evals",
        help="Graph eval reports directory, defaults to .evo/graph_evals",
    )
    graph_eval_summary_parser.add_argument(
        "--save",
        action="store_true",
        help="Save JSON and Markdown summary under .evo/graph_eval_summaries",
    )

    args = parser.parse_args()

    if args.command == "run":
        try:
            inputs = parse_skill_inputs(args.input)
        except ValueError as exc:
            parser.error(str(exc))

        workspace = Path(args.workspace).resolve()
        skills_dir = Path(args.skills_dir).resolve()

        try:
            asyncio.run(
                async_run(
                    task=args.task,
                    workspace=workspace,
                    skill_id=args.skill,
                    inputs=inputs,
                    skills_dir=skills_dir,
                    require_approval=args.require_approval,
                    mcp_config_path=(
                        Path(args.mcp_config).resolve()
                        if args.mcp_config
                        else None
                    ),
                )
            )
        except (KeyError, ValueError) as exc:
            parser.error(str(exc))

    if args.command == "replay":
        path = Path(args.trace)
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    event = json.loads(line)
                    print(json.dumps(event, ensure_ascii=False, indent=2, default=str))

    if args.command == "skills":
        handle_skills_command(args)

    if args.command == "eval":
        if args.eval_command == "run":
            try:
                inputs = parse_skill_inputs(args.input)
            except ValueError as exc:
                parser.error(str(exc))

            try:
                asyncio.run(
                    async_eval_run(
                        skill_id=args.skill,
                        workspace=Path(args.workspace).resolve(),
                        inputs=inputs,
                        skills_dir=Path(args.skills_dir).resolve(),
                        evals_dir=Path(args.evals_dir).resolve(),
                        limit=args.limit,
                    )
                )
            except (ValueError, KeyError) as exc:
                parser.error(str(exc))

        if args.eval_command == "report":
            found = find_report(Path(args.reports_dir), args.run_id)
            if found is None:
                parser.error(f"eval report not found: {args.run_id}")

            report, path = found
            print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
            print(f"\nMarkdown report: {path.with_suffix('.md')}")

    if args.command == "benchmark":
        if args.benchmark_command == "hotpotqa":
            try:
                asyncio.run(
                    async_benchmark_hotpotqa(
                        dataset_path=Path(args.dataset).resolve(),
                        benchmark_root=Path(args.benchmark_root).resolve(),
                        mode=args.mode,
                        limit=args.limit,
                        offset=args.offset,
                        level=args.level,
                        question_type=args.question_type,
                        balanced=args.balanced,
                        max_steps=args.max_steps,
                        reports_dir=Path(args.reports_dir).resolve(),
                    )
                )
            except (FileNotFoundError, ValueError, KeyError) as exc:
                parser.error(str(exc))

        if args.benchmark_command == "squad":
            try:
                asyncio.run(
                    async_benchmark_squad(
                        dataset_path=Path(args.dataset).resolve(),
                        benchmark_root=Path(args.benchmark_root).resolve(),
                        mode=args.mode,
                        limit=args.limit,
                        offset=args.offset,
                        order=args.order,
                        max_steps=args.max_steps,
                        reports_dir=Path(args.reports_dir).resolve(),
                    )
                )
            except (FileNotFoundError, ValueError, KeyError) as exc:
                parser.error(str(exc))

        if args.benchmark_command == "report":
            found = load_benchmark_report(
                Path(args.reports_dir).resolve(), args.benchmark_id
            )
            if found is None:
                parser.error(f"benchmark report not found: {args.benchmark_id}")

            report, path = found
            print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
            print_benchmark_report(report, path)

        if args.benchmark_command == "compare":
            baseline_found = load_benchmark_report(
                Path(args.reports_dir).resolve(), args.baseline
            )
            treatment_found = load_benchmark_report(
                Path(args.reports_dir).resolve(), args.treatment
            )
            if baseline_found is None:
                parser.error(f"baseline report not found: {args.baseline}")
            if treatment_found is None:
                parser.error(f"treatment report not found: {args.treatment}")

            comparison = compare_benchmark_reports(
                baseline_found[0], treatment_found[0]
            )
            print(json.dumps(comparison, ensure_ascii=False, indent=2))

    if args.command == "rag":
        try:
            if args.rag_command == "ingest":
                rag_ingest(
                    Path(args.corpus_dir).resolve(),
                    Path(args.index_path).resolve(),
                    args.max_chars,
                )
            elif args.rag_command == "search":
                rag_search_cli(
                    args.query,
                    Path(args.index_path).resolve(),
                    args.top_k,
                    args.filters,
                    args.evidence_only,
                )
            elif args.rag_command == "eval":
                rag_eval_cli(
                    cases_path=Path(args.cases).resolve(),
                    index_path=Path(args.index_path).resolve(),
                    top_k=args.top_k,
                    min_chunk_recall=args.min_chunk_recall,
                    min_term_recall=args.min_term_recall,
                    query_expansion=not args.no_query_expansion,
                    reports_dir=Path(args.reports_dir).resolve(),
                )
            elif args.rag_command == "freshness":
                rag_freshness_cli(
                    corpus_dir=Path(args.corpus_dir).resolve(),
                    index_path=Path(args.index_path).resolve(),
                )
        except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
            parser.error(str(exc))

    if args.command == "tutor":
        try:
            if args.tutor_command == "turn":
                asyncio.run(
                    async_tutor_turn(
                        learner_id=args.learner_id,
                        text=args.text,
                        concept=args.concept,
                        hint_depth=args.hint_depth,
                        workspace=Path(args.workspace).resolve(),
                        index_path=Path(args.index_path).resolve(),
                        profile_root=Path(args.profile_root).resolve(),
                        monitor_root=Path(args.monitor_root).resolve(),
                        policy=(
                            EducationPolicyCandidateStore(
                                Path(args.education_rsi_root).resolve()
                            ).active_policy()
                            if args.use_active_education_policy
                            else EducationPolicy(
                                min_evidence_count=args.min_evidence_count,
                                retrieval_top_k=args.retrieval_top_k,
                            )
                        ),
                        execute=args.execute,
                        model_routing=args.model_routing,
                        cost_config=args.cost_config,
                        teacher_judge=args.teacher_judge,
                    )
                )
            elif args.tutor_command == "status":
                tutor_status(
                    learner_id=args.learner_id,
                    profile_root=Path(args.profile_root).resolve(),
                    monitor_root=Path(args.monitor_root).resolve(),
                )
            elif args.tutor_command == "episode":
                asyncio.run(
                    async_tutor_episode_run(
                        spec_path=Path(args.spec).resolve(),
                        workspace=Path(args.workspace).resolve(),
                        index_path=Path(args.index_path).resolve(),
                        profile_root=Path(args.profile_root).resolve(),
                        monitor_root=Path(args.monitor_root).resolve(),
                        reports_dir=Path(args.reports_dir).resolve(),
                        policy=(
                            EducationPolicyCandidateStore(
                                Path(args.education_rsi_root).resolve()
                            ).active_policy()
                            if args.use_active_education_policy
                            else EducationPolicy(
                                min_evidence_count=args.min_evidence_count,
                                retrieval_top_k=args.retrieval_top_k,
                            )
                        ),
                        model_routing=args.model_routing,
                        cost_config=args.cost_config,
                        teacher_judge=args.teacher_judge,
                    )
                )
            elif args.tutor_command == "simulate":
                asyncio.run(
                    async_tutor_simulate(
                        learner_id=args.learner_id,
                        concept=args.concept,
                        misconception=args.misconception,
                        grade_band=args.grade_band,
                        goal=args.goal,
                        required_terms=args.required_term,
                        workspace=Path(args.workspace).resolve(),
                        index_path=Path(args.index_path).resolve(),
                        profile_root=Path(args.profile_root).resolve(),
                        monitor_root=Path(args.monitor_root).resolve(),
                        reports_dir=Path(args.reports_dir).resolve(),
                        policy=(
                            EducationPolicyCandidateStore(
                                Path(args.education_rsi_root).resolve()
                            ).active_policy()
                            if args.use_active_education_policy
                            else EducationPolicy(
                                min_evidence_count=args.min_evidence_count,
                                retrieval_top_k=args.retrieval_top_k,
                            )
                        ),
                        execute_graph=args.execute_graph,
                        teacher_judge=args.teacher_judge,
                        model_routing=args.model_routing,
                        cost_config=args.cost_config,
                    )
                )
        except (FileNotFoundError, ValueError) as exc:
            parser.error(str(exc))

    if args.command == "mastery-bench":
        try:
            mastery_fidelity_benchmark(
                cases_path=Path(args.cases).resolve(),
                report_root=Path(args.report_root).resolve(),
                save=args.save,
            )
        except (FileNotFoundError, ValueError) as exc:
            parser.error(str(exc))

    if args.command == "joint-bench":
        try:
            joint_pair_evolution_benchmark(
                cases_path=Path(args.cases).resolve(),
                report_root=Path(args.report_root).resolve(),
                save=args.save,
            )
        except (FileNotFoundError, ValueError) as exc:
            parser.error(str(exc))

    if args.command == "harness-bench":
        try:
            harness_architecture_benchmark(
                education_cases_path=Path(args.education_cases).resolve(),
                contract_cases_path=Path(args.contract_cases).resolve(),
                report_root=Path(args.report_root).resolve(),
                save=args.save,
            )
        except (FileNotFoundError, ValueError) as exc:
            parser.error(str(exc))

    if args.command == "harness-evolve":
        try:
            harness_architecture_evolution(
                education_cases_path=Path(args.education_cases).resolve(),
                train_contract_path=Path(args.train_contract_cases).resolve(),
                holdout_contract_path=Path(args.holdout_contract_cases).resolve(),
                rounds=args.rounds,
                population_size=args.population_size,
                train_ratio=args.train_ratio,
                report_root=Path(args.report_root).resolve(),
                save=args.save,
            )
        except (FileNotFoundError, ValueError) as exc:
            parser.error(str(exc))

    if args.command == "governed-rsi":
        try:
            governed_rsi_benchmark(
                education_cases_path=Path(args.education_cases).resolve(),
                train_contract_path=Path(args.train_contract_cases).resolve(),
                holdout_contract_path=Path(args.holdout_contract_cases).resolve(),
                rounds=args.rounds,
                population_size=args.population_size,
                split_ratio=args.split_ratio,
                improvement_margin=args.improvement_margin,
                tolerance=args.tolerance,
                report_root=Path(args.report_root).resolve(),
                save=args.save,
            )
        except (FileNotFoundError, ValueError) as exc:
            parser.error(str(exc))

    if args.command == "education-rsi":
        try:
            if args.education_rsi_command == "propose":
                education_rsi_propose(
                    monitor_roots=[
                        Path(item).resolve() for item in args.monitor_root
                    ],
                    store_root=Path(args.store_root).resolve(),
                    baseline_policy_path=(
                        Path(args.baseline_policy).resolve()
                        if args.baseline_policy
                        else None
                    ),
                    stability_report_path=(
                        Path(args.stability_report).resolve()
                        if args.stability_report
                        else None
                    ),
                )
            elif args.education_rsi_command == "replay":
                asyncio.run(
                    async_education_rsi_replay(
                        candidate_id=args.candidate_id,
                        episode_patterns=args.episode_patterns,
                        workspace=Path(args.workspace).resolve(),
                        index_path=Path(args.index_path).resolve(),
                        experiment_root=Path(args.experiment_root).resolve(),
                        store_root=Path(args.store_root).resolve(),
                        baseline_policy_path=(
                            Path(args.baseline_policy).resolve()
                            if args.baseline_policy
                            else None
                        ),
                    repeats=args.repeats,
                    )
                )
            elif args.education_rsi_command == "replay-stability":
                asyncio.run(
                    async_education_rsi_replay_stability(
                        candidate_id=args.candidate_id,
                        graph_id=args.graph,
                        evals_dir=Path(args.evals_dir).resolve(),
                        workspace=Path(args.workspace).resolve(),
                        experiment_root=Path(args.experiment_root).resolve(),
                        store_root=Path(args.store_root).resolve(),
                        repeats=args.repeats,
                        model_routing=(
                            Path(args.model_routing).resolve()
                            if args.model_routing
                            else None
                        ),
                        cost_config=(
                            Path(args.cost_config).resolve()
                            if args.cost_config
                            else None
                        ),
                    )
                )
            elif args.education_rsi_command == "status":
                education_rsi_status(Path(args.store_root).resolve())
            elif args.education_rsi_command == "approve":
                education_rsi_approve(
                    args.candidate_id,
                    approver=args.approver,
                    reason=args.reason,
                    store_root=Path(args.store_root).resolve(),
                    confirm=args.confirm,
                )
            elif args.education_rsi_command == "active-policy":
                education_rsi_active_policy(Path(args.store_root).resolve())
        except (FileNotFoundError, ValueError) as exc:
            parser.error(str(exc))

    if args.command == "rsi":
        try:
            if args.rsi_command == "propose":
                rsi_propose(args.report_patterns, Path(args.store_root).resolve())
            elif args.rsi_command == "run":
                asyncio.run(
                    async_rsi_run(
                        graph_id=args.graph,
                        workspace=Path(args.workspace).resolve(),
                        evals_dir=Path(args.evals_dir).resolve(),
                        report_patterns=args.report_patterns,
                        experiment_root=Path(args.experiment_root).resolve(),
                        promotions_root=Path(args.store_root).resolve(),
                        model_routing=args.model_routing,
                        cost_config=args.cost_config,
                    )
                )
            elif args.rsi_command == "status":
                rsi_status(Path(args.store_root).resolve())
            elif args.rsi_command == "approve":
                rsi_approve(
                    args.proposal_id,
                    approver=args.approver,
                    reason=args.reason,
                    promotions_root=Path(args.store_root).resolve(),
                    confirm=args.confirm,
                )
        except (FileNotFoundError, ValueError) as exc:
            parser.error(str(exc))

    if args.command == "graph":
        if args.graph_command == "list":
            for graph_id in list_builtin_graphs():
                graph = get_builtin_graph(graph_id)
                print(f"{graph_id:<36} {graph.scenario:<12} {graph.name}")

        if args.graph_command == "show":
            graph = get_builtin_graph(args.graph_id)
            print(
                json.dumps(
                    {
                        "id": graph.id,
                        "name": graph.name,
                        "description": graph.description,
                        "scenario": graph.scenario,
                        "skill_id": graph.skill_id,
                        "input_schema": graph.input_schema,
                        "start": graph.start,
                        "nodes": {
                            name: {
                                "kind": node.kind,
                                "description": node.description,
                                "next_node": node.next_node,
                                "allowed_tools": node.allowed_tools,
                                "tool_name": node.tool_name,
                                "structured_output": node.structured_output,
                                "model_role": node.model_role,
                                "allow_output_write": node.allow_output_write,
                                "checks": node.checks,
                                "route_output_path": node.route_output_path,
                                "routes": node.routes,
                                "max_steps": node.max_steps,
                                "retries": node.retries,
                            }
                            for name, node in graph.nodes.items()
                        },
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )

        if args.graph_command == "run":
            try:
                inputs = parse_skill_inputs(args.input)
            except ValueError as exc:
                parser.error(str(exc))

            try:
                asyncio.run(
                    async_graph_run(
                        graph_id=args.graph,
                        inputs=inputs,
                        workspace=Path(args.workspace).resolve(),
                        require_approval=args.require_approval,
                        model_routing=args.model_routing,
                        cost_config=args.cost_config,
                        use_active_routing=args.use_active_routing,
                        promotions_root=Path(args.promotions_root).resolve(),
                    )
                )
            except (FileNotFoundError, KeyError, ValueError) as exc:
                parser.error(str(exc))

        if args.graph_command == "resume":
            try:
                asyncio.run(
                    async_graph_resume(
                        run_id=args.run_id,
                        workspace=Path(args.workspace).resolve(),
                        require_approval=args.require_approval,
                        model_routing=args.model_routing,
                        cost_config=args.cost_config,
                        use_active_routing=args.use_active_routing,
                        promotions_root=Path(args.promotions_root).resolve(),
                    )
                )
            except (FileNotFoundError, KeyError, ValueError) as exc:
                parser.error(str(exc))

        if args.graph_command == "doctor":
            try:
                graph_doctor(
                    run_id=args.run_id,
                    workspace=Path(args.workspace).resolve(),
                    save=args.save,
                )
            except (FileNotFoundError, KeyError, ValueError) as exc:
                parser.error(str(exc))

        if args.graph_command == "routing":
            promotions_root = Path(args.promotions_root).resolve()
            try:
                if args.graph_routing_command == "status":
                    routing_promotion_status(args.graph, promotions_root)
                elif args.graph_routing_command == "promote":
                    routing_promotion_promote(
                        graph_id=args.graph,
                        report_path=Path(args.report).resolve(),
                        variant=args.variant,
                        approver=args.approver,
                        reason=args.reason,
                        promotions_root=promotions_root,
                        confirm=args.confirm,
                    )
                elif args.graph_routing_command == "rollback":
                    routing_promotion_rollback(
                        graph_id=args.graph,
                        approver=args.approver,
                        reason=args.reason,
                        promotions_root=promotions_root,
                        confirm=args.confirm,
                    )
            except (FileNotFoundError, ValueError) as exc:
                parser.error(str(exc))

        if args.graph_command == "eval":
            if args.graph_eval_command == "run":
                try:
                    inputs = parse_skill_inputs(args.input)
                except ValueError as exc:
                    parser.error(str(exc))

                try:
                    asyncio.run(
                        async_graph_eval_run(
                            graph_id=args.graph,
                            workspace=Path(args.workspace).resolve(),
                            inputs=inputs,
                            evals_dir=Path(args.evals_dir).resolve(),
                            reports_dir=Path(args.reports_dir).resolve(),
                            limit=args.limit,
                            offset=args.offset,
                            model_routing=args.model_routing,
                            cost_config=args.cost_config,
                            use_active_routing=args.use_active_routing,
                            promotions_root=Path(args.promotions_root).resolve(),
                            executor_ablations=set(args.ablate),
                            repeats=args.repeats,
                        )
                    )
                except (FileNotFoundError, KeyError, ValueError) as exc:
                    parser.error(str(exc))

            if args.graph_eval_command == "report":
                found = find_graph_eval_report(
                    Path(args.reports_dir).resolve(),
                    args.run_id,
                )
                if found is None:
                    parser.error(f"graph eval report not found: {args.run_id}")

                report, path = found
                print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
                print(f"\nMarkdown report: {path.with_suffix('.md')}")

            if args.graph_eval_command == "summary":
                try:
                    graph_eval_summary(
                        graph_id=args.graph,
                        reports_dir=Path(args.reports_dir).resolve(),
                        save=args.save,
                    )
                except (FileNotFoundError, ValueError) as exc:
                    parser.error(str(exc))

            if args.graph_eval_command == "routing-ab":
                try:
                    asyncio.run(
                        async_graph_routing_experiment(
                            graph_id=args.graph,
                            workspace=Path(args.workspace).resolve(),
                            evals_dir=Path(args.evals_dir).resolve(),
                            reports_dir=Path(args.reports_dir).resolve(),
                            experiment_root=Path(args.experiment_root).resolve(),
                            baseline_name=args.baseline_name,
                            candidate_name=args.candidate_name,
                            baseline_model_routing=args.baseline_model_routing,
                            candidate_model_routing=args.candidate_model_routing,
                            baseline_cost_config=args.baseline_cost_config,
                            candidate_cost_config=args.candidate_cost_config,
                            limit=args.limit,
                        )
                    )
                except (FileNotFoundError, ValueError) as exc:
                    parser.error(str(exc))

            if args.graph_eval_command == "stability":
                try:
                    graph_eval_stability(
                        reports_dir=Path(args.reports_dir).resolve(),
                        k=args.k,
                        save=args.save,
                    )
                except (FileNotFoundError, ValueError) as exc:
                    parser.error(str(exc))
