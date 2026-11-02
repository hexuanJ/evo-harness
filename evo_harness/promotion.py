"""Human-approved promotion and rollback for routing configurations."""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .config import (
    ConfigValidationError,
    load_model_routing_config,
    parse_model_routing_config,
)


PROMOTIONABLE_DECISIONS = {
    "candidate_for_promotion_after_human_review",
}


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_json(value: Any) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return sha256_bytes(encoded)


def safe_graph_id(graph_id: str) -> str:
    value = "".join(
        ch if ch.isalnum() or ch in "-_." else "-"
        for ch in graph_id.lower()
    ).strip("-.")
    if not value:
        raise ValueError("graph id cannot be emptied into a safe file name")
    return value


def inspect_model_routing_config(path: str | Path) -> dict[str, Any]:
    """Validate a file and return path/content identities used by promotion."""

    config_path = Path(path).resolve()
    raw_bytes = config_path.read_bytes()
    try:
        raw_value = json.loads(raw_bytes.decode("utf-8"))
    except Exception as exc:
        raise ConfigValidationError(
            f"model routing config is not valid JSON: {config_path}"
        ) from exc
    config = parse_model_routing_config(raw_value, str(config_path))
    return {
        "path": str(config_path),
        "raw_sha256": sha256_bytes(raw_bytes),
        "canonical_sha256": sha256_json(raw_value),
        "config_version": config.version,
    }


@dataclass
class RoutingPromotionRecord:
    promotion_id: str
    action: str
    graph_id: str
    decision: str
    experiment_id: str
    experiment_report: str
    experiment_sha256: str
    variant: str | None
    config_path: str
    config_sha256: str
    canonical_config_sha256: str
    config_version: int
    approver: str
    approved_at: float
    reason: str
    previous: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ActiveRouting:
    schema_version: int
    graph_id: str
    action: str
    config_path: str
    config_sha256: str
    canonical_config_sha256: str
    config_version: int
    promotion_id: str
    experiment_id: str
    experiment_report: str
    experiment_sha256: str
    variant: str | None
    approver: str
    approved_at: float
    reason: str
    previous: dict[str, Any] | None = None
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class RoutingPromotionError(ValueError):
    """Raised when a routing promotion would violate the promotion gate."""


class RoutingPromotionStore:
    """Append-only history plus one atomic active pointer per graph."""

    def __init__(self, root: str | Path = Path(".evo/routing_promotions")):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _active_path(self, graph_id: str) -> Path:
        return self.root / f"{safe_graph_id(graph_id)}.active.json"

    def _history_path(self, graph_id: str) -> Path:
        return self.root / f"{safe_graph_id(graph_id)}.history.jsonl"

    def _atomic_write(self, path: Path, value: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        temp_path.write_text(
            json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )
        os.replace(temp_path, path)

    def current(self, graph_id: str) -> ActiveRouting | None:
        path = self._active_path(graph_id)
        if not path.exists():
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
        return ActiveRouting(**raw)

    def history(self, graph_id: str) -> list[dict[str, Any]]:
        path = self._history_path(graph_id)
        if not path.exists():
            return []
        return [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    @staticmethod
    def _validate_experiment(
        report_path: str | Path,
        graph_id: str,
        variant: str,
    ) -> tuple[dict[str, Any], str]:
        experiment_path = Path(report_path).resolve()
        if not experiment_path.exists():
            raise RoutingPromotionError(
                f"experiment report does not exist: {experiment_path}"
            )
        raw_bytes = experiment_path.read_bytes()
        try:
            report = json.loads(raw_bytes.decode("utf-8"))
        except Exception as exc:
            raise RoutingPromotionError(
                f"experiment report is not valid JSON: {experiment_path}"
            ) from exc

        if report.get("graph_id") != graph_id:
            raise RoutingPromotionError(
                "experiment graph does not match promotion target: "
                f"{report.get('graph_id')!r} != {graph_id!r}"
            )
        if report.get("decision") not in PROMOTIONABLE_DECISIONS:
            raise RoutingPromotionError(
                "experiment decision is not promotionable: "
                f"{report.get('decision')!r}"
            )
        if report.get("recommended_variant") != variant:
            raise RoutingPromotionError(
                f"variant {variant!r} is not the experiment winner "
                f"{report.get('recommended_variant')!r}"
            )

        matching_variants = [
            item for item in report.get("variants", [])
            if item.get("name") == variant
        ]
        if len(matching_variants) != 1:
            raise RoutingPromotionError(
                f"experiment does not contain exactly one variant named {variant!r}"
            )
        if not matching_variants[0].get("model_routing"):
            raise RoutingPromotionError(
                "winning variant has no model routing file and cannot become active"
            )
        return report, sha256_bytes(raw_bytes)

    def promote(
        self,
        *,
        graph_id: str,
        report_path: str | Path,
        variant: str,
        approver: str,
        reason: str,
        confirm: bool = False,
    ) -> ActiveRouting:
        if not confirm:
            raise RoutingPromotionError("promotion requires explicit confirm=true")
        if not approver.strip():
            raise RoutingPromotionError("promotion requires a named approver")
        if not reason.strip():
            raise RoutingPromotionError("promotion requires a review reason")

        report, experiment_sha = self._validate_experiment(
            report_path,
            graph_id,
            variant,
        )
        variant_rows = [
            item for item in report.get("variants", [])
            if item.get("name") == variant
        ]
        config_identity = inspect_model_routing_config(
            variant_rows[0]["model_routing"]
        )

        current = self.current(graph_id)
        previous: dict[str, Any] | None = None
        if current is not None:
            if current.config_sha256 == config_identity["raw_sha256"]:
                raise RoutingPromotionError(
                    "candidate config hash equals the active routing config"
                )
            previous = current.to_dict()

        promoted_at = time.time()
        record = RoutingPromotionRecord(
            promotion_id=uuid.uuid4().hex,
            action="promote",
            graph_id=graph_id,
            decision=str(report["decision"]),
            experiment_id=str(report["experiment_id"]),
            experiment_report=str(Path(report_path).resolve()),
            experiment_sha256=experiment_sha,
            variant=variant,
            config_path=config_identity["path"],
            config_sha256=config_identity["raw_sha256"],
            canonical_config_sha256=config_identity["canonical_sha256"],
            config_version=config_identity["config_version"],
            approver=approver.strip(),
            approved_at=promoted_at,
            reason=reason.strip(),
            previous=previous,
        )
        active = ActiveRouting(
            schema_version=1,
            graph_id=graph_id,
            action=record.action,
            config_path=record.config_path,
            config_sha256=record.config_sha256,
            canonical_config_sha256=record.canonical_config_sha256,
            config_version=record.config_version,
            promotion_id=record.promotion_id,
            experiment_id=record.experiment_id,
            experiment_report=record.experiment_report,
            experiment_sha256=record.experiment_sha256,
            variant=record.variant,
            approver=record.approver,
            approved_at=record.approved_at,
            reason=record.reason,
            previous=previous,
            updated_at=promoted_at,
        )
        return self._commit(graph_id, record, active)

    def rollback(
        self,
        *,
        graph_id: str,
        approver: str,
        reason: str,
        confirm: bool = False,
    ) -> ActiveRouting:
        if not confirm:
            raise RoutingPromotionError("rollback requires explicit confirm=true")
        if not approver.strip():
            raise RoutingPromotionError("rollback requires a named approver")
        if not reason.strip():
            raise RoutingPromotionError("rollback requires an incident/review reason")

        current = self.current(graph_id)
        if current is None:
            raise RoutingPromotionError(f"no active routing to roll back: {graph_id}")
        if not current.previous:
            raise RoutingPromotionError(
                "active routing has no previous snapshot; cannot roll back"
            )
        previous = dict(current.previous)
        config_identity = inspect_model_routing_config(previous["config_path"])
        if previous["config_sha256"] != config_identity["raw_sha256"]:
            raise RoutingPromotionError(
                "previous routing config changed after promotion; rollback denied"
            )
        if previous["canonical_config_sha256"] != config_identity["canonical_sha256"]:
            raise RoutingPromotionError(
                "previous routing config semantic hash changed; rollback denied"
            )

        promoted_at = time.time()
        record = RoutingPromotionRecord(
            promotion_id=uuid.uuid4().hex,
            action="rollback",
            graph_id=graph_id,
            decision="human_approved_rollback",
            experiment_id=current.experiment_id,
            experiment_report=current.experiment_report,
            experiment_sha256=current.experiment_sha256,
            variant=previous.get("variant"),
            config_path=config_identity["path"],
            config_sha256=config_identity["raw_sha256"],
            canonical_config_sha256=config_identity["canonical_sha256"],
            config_version=config_identity["config_version"],
            approver=approver.strip(),
            approved_at=promoted_at,
            reason=reason.strip(),
            previous=current.to_dict(),
        )
        active = ActiveRouting(
            schema_version=1,
            graph_id=graph_id,
            action=record.action,
            config_path=record.config_path,
            config_sha256=record.config_sha256,
            canonical_config_sha256=record.canonical_config_sha256,
            config_version=record.config_version,
            promotion_id=record.promotion_id,
            experiment_id=record.experiment_id,
            experiment_report=record.experiment_report,
            experiment_sha256=record.experiment_sha256,
            variant=record.variant,
            approver=record.approver,
            approved_at=record.approved_at,
            reason=record.reason,
            previous=current.to_dict(),
            updated_at=promoted_at,
        )
        return self._commit(graph_id, record, active)

    def _commit(
        self,
        graph_id: str,
        record: RoutingPromotionRecord,
        active: ActiveRouting,
    ) -> ActiveRouting:
        history_path = self._history_path(graph_id)
        history_path.parent.mkdir(parents=True, exist_ok=True)
        with history_path.open("a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(record.to_dict(), ensure_ascii=False, default=str) + "\n"
            )
        self._atomic_write(self._active_path(graph_id), active.to_dict())
        return active

    def active_model_routing_path(self, graph_id: str) -> Path:
        """Return a config path only after current and historical hashes match."""

        current = self.current(graph_id)
        if current is None:
            raise RoutingPromotionError(
                f"no active routing promotion for graph: {graph_id}"
            )
        active_path = Path(current.config_path)
        if not active_path.exists():
            raise RoutingPromotionError(
                f"active routing file is missing for graph: {graph_id}"
            )
        raw_sha256 = sha256_bytes(active_path.read_bytes())
        if current.config_sha256 != raw_sha256:
            raise RoutingPromotionError(
                f"active routing file hash mismatch for graph: {graph_id}"
            )
        identity = inspect_model_routing_config(current.config_path)
        if current.canonical_config_sha256 != identity["canonical_sha256"]:
            raise RoutingPromotionError(
                f"active routing semantic hash mismatch for graph: {graph_id}"
            )
        return Path(identity["path"])
