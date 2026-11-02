"""Resolve GraphNode model roles into isolated model clients."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .config import ModelRoute, ModelRoutingConfig


@dataclass(frozen=True)
class RoutedModel:
    model: Any
    role: str
    route: ModelRoute
    routing_source: str


class ModelRouter:
    """Use role configuration while retaining one auditable routing source."""

    def __init__(
        self,
        default_model: Any,
        config: ModelRoutingConfig,
    ):
        self.default_model = default_model
        self.config = config

    def route(self, role: str | None) -> RoutedModel:
        resolved_role, model_route = self.config.route_for(role)
        if hasattr(self.default_model, "with_route"):
            model = self.default_model.with_route(model_route)
        else:
            # Test fakes and external model adapters can ignore route overrides,
            # but still get the resolved model identity attached for trace.
            model = self.default_model
            if hasattr(model, "model"):
                try:
                    model = copy_model_identity(model, model_route.model)
                except Exception:
                    model = self.default_model
        return RoutedModel(
            model=model,
            role=resolved_role,
            route=model_route,
            routing_source=self.config.source,
        )


def copy_model_identity(model: Any, model_name: str) -> Any:
    """Best-effort immutable identity copy for non-harness model adapters."""

    clone = object.__new__(type(model))
    clone.__dict__.update(model.__dict__)
    clone.model = model_name
    return clone
