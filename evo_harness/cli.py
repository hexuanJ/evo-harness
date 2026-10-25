from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from .events import JsonlEventStore
from .loop import AgentLoop
from .model import OpenAICompatibleModel
from .policy import default_policy
from .skills import SkillRegistry
from .tools import default_registry


def build_agent(workspace: Path) -> AgentLoop:
    policy = default_policy(workspace)
    registry = default_registry()
    event_store = JsonlEventStore(Path(".evo/runs"))
    model = OpenAICompatibleModel()
    return AgentLoop(model=model, registry=registry, policy=policy, event_store=event_store)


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
) -> None:
    agent = build_agent(workspace)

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
