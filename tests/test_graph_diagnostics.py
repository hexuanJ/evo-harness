import json
from pathlib import Path

from evo_harness.events import JsonlEventStore
from evo_harness.graph import GraphCheckpointStore, GraphState
from evo_harness.graph_diagnostics import diagnose_graph_run
from evo_harness.events import Event


def test_diagnose_invalid_json_failure_as_resumable(tmp_path: Path):
    run_id = "run-1"
    checkpoint_store = GraphCheckpointStore(tmp_path / "checkpoints")
    event_store = JsonlEventStore(tmp_path / "runs")
    checkpoint_store.save(
        run_id,
        "edu.explain-concept.graph",
        "failed",
        "concept_planner",
        GraphState(inputs={"concept": "x"}, outputs={"read_material": {"material": "m"}}),
        ["read_material"],
    )
    event_store.append(
        Event(
            type="graph.failed",
            run_id=run_id,
            data={
                "active_node": "concept_planner",
                "error": "RuntimeError: node concept_planner failed: model did not return a valid JSON object",
                "failure_type": "llm_invalid_json",
            },
        )
    )

    diagnosis = diagnose_graph_run(run_id, checkpoint_store, event_store)
    assert diagnosis.status == "failed"
    assert diagnosis.failure_type == "llm_invalid_json"
    assert diagnosis.resumable is True
    assert diagnosis.active_node == "concept_planner"
    assert diagnosis.completed_nodes == ["read_material"]
    assert "JSON repair" in diagnosis.recommendation
