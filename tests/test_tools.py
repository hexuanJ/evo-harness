import asyncio
import json

from evo_harness.policy import default_policy
from evo_harness.tools import default_registry


def test_select_evidence_ranks_title_and_text_overlap(tmp_path):
    path = tmp_path / "contexts.json"
    path.write_text(
        json.dumps(
            {
                "candidate_contexts": [
                    {"title": "Paris", "text": "Paris is a city."},
                    {"title": "Cat", "text": "A cat is an animal."},
                ]
            }
        ),
        encoding="utf-8",
    )
    registry = default_registry()
    tool = registry.get("select_evidence")
    result = asyncio.run(
        tool.handler(
            {"path": str(path), "query": "What city is Paris?", "top_k": 1},
            default_policy(tmp_path),
        )
    )

    assert result.ok is True
    assert result.data["selected"][0]["title"] == "Paris"
