from pathlib import Path

from evo_harness.policy import default_policy
from evo_harness.tools import default_registry


def test_fs_write_is_limited_to_output(tmp_path: Path):
    policy = default_policy(tmp_path)
    registry = default_registry()
    tool = registry.get("fs_write")

    import asyncio

    result = asyncio.run(
        tool.handler(
            {
                "path": "output/ok.txt",
                "content": "hello",
            },
            policy,
        )
    )

    assert result.ok is True
    assert (tmp_path / "output" / "ok.txt").exists()


def test_fs_write_outside_output_is_denied(tmp_path: Path):
    policy = default_policy(tmp_path)
    registry = default_registry()
    tool = registry.get("fs_write")

    import asyncio

    result = asyncio.run(
        tool.handler(
            {
                "path": "secret.txt",
                "content": "hello",
            },
            policy,
        )
    )

    assert result.ok is False
    assert result.error is not None
    assert "只允许写 output 目录" in result.error
