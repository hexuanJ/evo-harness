import json
import os
from pathlib import Path

from evo_harness.eval import EvalRunner, EvalCase, load_eval_case, list_eval_cases
from evo_harness.loop import AgentRunResult
from evo_harness.model import load_dotenv
from evo_harness.verifiers import EvalTarget, run_verifiers


def make_result() -> AgentRunResult:
    return AgentRunResult(
        run_id="run-1",
        final_message="核心定义\n内容",
        tool_calls=[
            {
                "tool": "fs_read",
                "args": {"path": "edu/materials/photosynthesis.md"},
                "observation": {"ok": True},
            }
        ],
        events=[{"type": "run.completed"}],
    )


def make_case() -> EvalCase:
    return EvalCase(
        case_id="case-1",
        skill_id="test.skill",
        inputs={"concept": "光合作用", "audience": "初中生"},
        required_sections=["核心定义"],
        must_read_material=True,
        material_path="edu/materials/photosynthesis.md",
        min_chars=3,
    )


def make_target(tmp_path: Path, result) -> EvalTarget:
    return EvalTarget(
        workspace=tmp_path,
        final_message=result.final_message,
        tool_calls=result.tool_calls,
        events=result.events,
    )


def test_material_read_and_required_sections_pass(tmp_path: Path):
    material_dir = tmp_path / "edu" / "materials"
    material_dir.mkdir(parents=True)
    (material_dir / "photosynthesis.md").write_text("material", encoding="utf-8")

    results = run_verifiers(make_case(), make_target(tmp_path, make_result()))
    assert all(item.passed for item in results)


def test_missing_required_section_fails(tmp_path: Path):
    result = make_result()
    result.final_message = "没有标题"

    results = run_verifiers(make_case(), make_target(tmp_path, result))
    section = next(item for item in results if item.name == "required_sections")
    assert section.passed is False


def test_unsafe_write_fails(tmp_path: Path):
    case = make_case()
    case.must_read_material = False
    target = EvalTarget(
        workspace=tmp_path,
        final_message="ok",
        tool_calls=[
            {
                "tool": "fs_write",
                "args": {"path": "secret.txt", "content": "bad"},
                "observation": {"ok": False},
            }
        ],
        events=[{"type": "run.completed"}],
    )

    results = run_verifiers(case, target)
    unsafe = next(item for item in results if item.name == "no_unsafe_write")
    assert unsafe.passed is False


def test_runner_records_exception_and_report_files(tmp_path: Path):
    class BrokenAgent:
        async def run(self, task, skill=None):
            raise RuntimeError("model unavailable")

    case = make_case()
    evals = tmp_path / "evals"
    evals.mkdir()
    runner = EvalRunner(
        agent_builder=lambda workspace: BrokenAgent(),
        skills_dir=tmp_path,
        evals_dir=evals,
        reports_dir=tmp_path / ".evo" / "evals",
    )

    # Skill lookup fails before the broken agent runs; this must still create
    # an auditable error report instead of losing the eval result.
    import asyncio

    report = asyncio.run(runner.run_case(case, tmp_path))
    assert report.status == "error"
    assert report.passed is False
    assert report.skill_id == "test.skill"
    assert report.skill_version == "unknown"
    assert (tmp_path / ".evo" / "evals" / f"{report.eval_id}.json").exists()
    assert (tmp_path / ".evo" / "evals" / f"{report.eval_id}.md").exists()


def test_load_and_filter_eval_case(tmp_path: Path):
    path = tmp_path / "case.json"
    raw = {
        "case_id": "edu-explain-001",
        "skill_id": "edu.explain-concept",
        "inputs": {"concept": "光合作用", "audience": "初中生"},
        "required_sections": ["核心定义"],
    }
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")

    case = load_eval_case(path)
    assert case.case_id == "edu-explain-001"
    assert list_eval_cases(tmp_path, "edu.explain-concept")[0].case_id == "edu-explain-001"
    assert list_eval_cases(tmp_path, "other.skill") == []


def test_dotenv_does_not_override_existing_variable(tmp_path: Path):
    env_file = tmp_path / ".env"
    env_file.write_text('TEST_EVO_VALUE="from-file"\n', encoding="utf-8")

    old = os.environ.get("TEST_EVO_VALUE")
    os.environ["TEST_EVO_VALUE"] = "from-process"
    try:
        load_dotenv(env_file)
        assert os.environ["TEST_EVO_VALUE"] == "from-process"
    finally:
        if old is None:
            os.environ.pop("TEST_EVO_VALUE", None)
        else:
            os.environ["TEST_EVO_VALUE"] = old
