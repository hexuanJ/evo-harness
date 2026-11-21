import asyncio

import pytest

import evo_harness.cli as cli


def test_async_graph_eval_run_propagates_executor_ablations(monkeypatch, tmp_path):
    captured = {}

    class FakeRunner:
        def __init__(self, *, graph_runner_builder, graph_provider, evals_dir, reports_dir):
            captured["graph_runner_builder"] = graph_runner_builder
            captured["graph_provider"] = graph_provider
            captured["evals_dir"] = evals_dir
            captured["reports_dir"] = reports_dir

        async def run_graph(self, graph_id, workspace, **kwargs):
            captured["graph_id"] = graph_id
            captured["workspace"] = workspace
            captured["run_graph_kwargs"] = kwargs
            return []

    monkeypatch.setattr(cli, "list_graph_eval_cases", lambda evals_dir, graph_id: [object()])
    monkeypatch.setattr(cli, "GraphEvalRunner", FakeRunner)
    monkeypatch.setattr(cli, "print_graph_eval_reports", lambda reports: None)

    def fake_build_graph_runner(workspace, **kwargs):
        captured["build_kwargs"] = kwargs
        return workspace

    monkeypatch.setattr(cli, "build_graph_runner", fake_build_graph_runner)

    asyncio.run(
        cli.async_graph_eval_run(
            graph_id="edu.explain-concept.graph",
            workspace=tmp_path,
            inputs={},
            evals_dir=tmp_path / "evals",
            reports_dir=tmp_path / "reports",
            limit=None,
            offset=0,
            model_routing=tmp_path / "routing.json",
            executor_ablations={"schema_validation", "content_guard"},
        )
    )

    workspace = tmp_path / "probe"
    workspace.mkdir()
    builder = captured["graph_runner_builder"]
    assert builder(workspace) is workspace
    assert captured["build_kwargs"]["executor_ablations"] == {
        "schema_validation",
        "content_guard",
    }
    assert captured["run_graph_kwargs"]["limit"] is None
    assert captured["run_graph_kwargs"]["repeats"] == 1


def test_async_graph_eval_run_rejects_unknown_ablation(tmp_path):
    with pytest.raises(ValueError, match="unknown executor ablations"):
        asyncio.run(
            cli.async_graph_eval_run(
                graph_id="edu.explain-concept.graph",
                workspace=tmp_path,
                inputs={},
                evals_dir=tmp_path / "evals",
                reports_dir=tmp_path / "reports",
                limit=None,
                offset=0,
                executor_ablations={"rewrite_source"},
            )
        )
