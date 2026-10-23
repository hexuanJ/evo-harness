from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from .events import JsonlEventStore
from .loop import AgentLoop
from .model import OpenAICompatibleModel
from .policy import default_policy
from .tools import default_registry


def build_agent(workspace: Path) -> AgentLoop:
    policy = default_policy(workspace)
    registry = default_registry()
    event_store = JsonlEventStore(Path(".evo/runs"))
    model = OpenAICompatibleModel()
    return AgentLoop(model=model, registry=registry, policy=policy, event_store=event_store)


async def async_run(task: str, workspace: Path) -> None:
    agent = build_agent(workspace)
    result = await agent.run(task)

    print("\n=== Run ID ===")
    print(result.run_id)

    print("\n=== Tool Calls ===")
    print(json.dumps(result.tool_calls, ensure_ascii=False, indent=2, default=str))

    print("\n=== Final Answer ===")
    print(result.final_message)

    print("\n=== Trace ===")
    print(f".evo/runs/{result.run_id}.jsonl")


def main() -> None:
    parser = argparse.ArgumentParser(prog="evo-harness")
    sub = parser.add_subparsers(dest="command", required=True)

    run_parser = sub.add_parser("run", help="Run an agent task")
    run_parser.add_argument("task", help="Natural language task")
    run_parser.add_argument(
        "--workspace",
        default="./workspace",
        help="Workspace directory, defaults to ./workspace",
    )

    replay_parser = sub.add_parser("replay", help="Read a JSONL trace")
    replay_parser.add_argument("trace", help="Path to trace JSONL")

    args = parser.parse_args()

    if args.command == "run":
        workspace = Path(args.workspace).resolve()
        asyncio.run(async_run(args.task, workspace))

    if args.command == "replay":
        path = Path(args.trace)
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    event = json.loads(line)
                    print(json.dumps(event, ensure_ascii=False, indent=2, default=str))
