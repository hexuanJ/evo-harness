import json
import time
from pathlib import Path

import pytest

from evo_harness.config import load_model_routing_config
from evo_harness.promotion import (
    RoutingPromotionError,
    RoutingPromotionStore,
    inspect_model_routing_config,
    sha256_bytes,
)


def make_config(path: Path, model: str = "candidate-model") -> Path:
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "default": {"model": model, "temperature": 0},
                "roles": {
                    "planner": {"model": model, "temperature": 0},
                    "writer": {"model": model, "temperature": 0},
                },
            }
        ),
        encoding="utf-8",
    )
    return path


def make_experiment(
    path: Path,
    config_path: Path,
    *,
    decision: str = "candidate_for_promotion_after_human_review",
    variant: str = "candidate",
    baseline_config: Path | None = None,
) -> Path:
    path.write_text(
        json.dumps(
            {
                "experiment_id": "exp-1",
                "graph_id": "edu.explain-concept.graph",
                "decision": decision,
                "recommended_variant": variant,
                "variants": [
                    {
                        "name": "baseline",
                        "model_routing": str(baseline_config) if baseline_config else None,
                    },
                    {"name": "candidate", "model_routing": str(config_path)},
                ],
            }
        ),
        encoding="utf-8",
    )
    return path


def test_promotion_requires_candidate_decision_and_named_approver(tmp_path: Path):
    store = RoutingPromotionStore(tmp_path / "store")
    config = make_config(tmp_path / "candidate.json")
    report = make_experiment(
        tmp_path / "report.json",
        config,
        decision="tie_no_promotion",
    )

    with pytest.raises(RoutingPromotionError, match="not promotionable"):
        store.promote(
            graph_id="edu.explain-concept.graph",
            report_path=report,
            variant="candidate",
            approver="alice",
            reason="passed A/B",
            confirm=True,
        )
    with pytest.raises(RoutingPromotionError, match="explicit confirm"):
        store.promote(
            graph_id="edu.explain-concept.graph",
            report_path=make_experiment(tmp_path / "good.json", config),
            variant="candidate",
            approver="alice",
            reason="passed A/B",
        )
    assert store.history("edu.explain-concept.graph") == []


def test_promote_rollback_and_hash_guard(tmp_path: Path):
    store = RoutingPromotionStore(tmp_path / "store")
    graph_id = "edu.explain-concept.graph"
    baseline = make_config(tmp_path / "baseline.json", "baseline-model")
    candidate = make_config(tmp_path / "candidate.json", "candidate-model")
    baseline_report = make_experiment(
        tmp_path / "baseline-report.json",
        baseline,
        variant="baseline",
        baseline_config=baseline,
    )
    candidate_report = make_experiment(tmp_path / "candidate-report.json", candidate)

    store.promote(
        graph_id=graph_id,
        report_path=baseline_report,
        variant="baseline",
        approver="carol",
        reason="seed known-good baseline",
        confirm=True,
    )

    promoted = store.promote(
        graph_id=graph_id,
        report_path=candidate_report,
        variant="candidate",
        approver="alice",
        reason="A/B passed with equal quality and fewer tokens",
        confirm=True,
    )
    assert promoted.config_path == str(candidate.resolve())
    assert promoted.previous is not None
    assert promoted.previous["config_path"] == str(baseline.resolve())
    assert store.active_model_routing_path(graph_id) == candidate.resolve()
    assert load_model_routing_config(candidate).default.model == "candidate-model"
    assert len(store.history(graph_id)) == 2

    with pytest.raises(RoutingPromotionError, match="hash mismatch"):
        candidate.write_text("not json", encoding="utf-8")
        store.active_model_routing_path(graph_id)

    tampered = {
        "version": 1,
        "default": {"model": "tampered", "temperature": 0},
        "roles": {
            "planner": {"model": "tampered", "temperature": 0},
            "writer": {"model": "tampered", "temperature": 0},
        },
    }
    candidate.write_text(
        json.dumps(
            tampered
        ),
        encoding="utf-8",
    )
    # Simulate a tampered active pointer whose raw hash was updated too; the
    # canonical/semantic hash must still catch the content change.
    active_path = store._active_path(graph_id)
    active = json.loads(active_path.read_text(encoding="utf-8"))
    active["config_sha256"] = sha256_bytes(candidate.read_bytes())
    active_path.write_text(json.dumps(active), encoding="utf-8")
    with pytest.raises(RoutingPromotionError, match="semantic hash mismatch"):
        store.active_model_routing_path(graph_id)

    rolled_back = store.rollback(
        graph_id=graph_id,
        approver="bob",
        reason="restore known-good routing",
        confirm=True,
    )
    assert rolled_back.config_path == str(baseline.resolve())
    assert rolled_back.previous["config_path"] == str(candidate.resolve())
    assert store.active_model_routing_path(graph_id) == baseline.resolve()
    assert [item["action"] for item in store.history(graph_id)] == [
        "promote",
        "promote",
        "rollback",
    ]


def test_inspect_model_routing_config_returns_raw_and_semantic_hashes(tmp_path: Path):
    path = make_config(tmp_path / "config.json")
    identity = inspect_model_routing_config(path)
    assert identity["config_version"] == 1
    assert identity["raw_sha256"] != identity["canonical_sha256"]
