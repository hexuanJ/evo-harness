"""Versioned, explicit configuration for model routing and prices."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .costs import CostCalculator, ModelPrice


class ConfigValidationError(ValueError):
    """Raised when a versioned harness configuration is malformed."""


@dataclass(frozen=True)
class ModelRoute:
    model: str
    temperature: float = 0.2
    max_completion_tokens: int | None = None


@dataclass(frozen=True)
class ModelRoutingConfig:
    version: int
    default: ModelRoute
    roles: dict[str, ModelRoute] = field(default_factory=dict)
    source: str = "<memory>"

    def route_for(self, role: str | None) -> tuple[str, ModelRoute]:
        normalized = role or "default"
        if normalized == "default":
            return normalized, self.default
        if normalized not in self.roles:
            known = ", ".join(sorted({"default", *self.roles}))
            raise ConfigValidationError(
                f"model role {normalized!r} is not configured; known roles: {known}"
            )
        return normalized, self.roles[normalized]


def _require_object(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigValidationError(f"{name} must be an object")
    return value


def parse_model_route(raw: Any, name: str) -> ModelRoute:
    value = _require_object(raw, f"model route {name}")
    model = value.get("model")
    if not isinstance(model, str) or not model.strip():
        raise ConfigValidationError(
            f"model route {name}.model must be a non-empty string"
        )
    temperature = value.get("temperature", 0.2)
    if not isinstance(temperature, (int, float)) or isinstance(temperature, bool):
        raise ConfigValidationError(f"model route {name}.temperature must be a number")
    if not 0 <= float(temperature) <= 2:
        raise ConfigValidationError(f"model route {name}.temperature must be in [0, 2]")
    max_tokens = value.get("max_completion_tokens")
    if max_tokens is not None:
        if not isinstance(max_tokens, int) or isinstance(max_tokens, bool) or max_tokens <= 0:
            raise ConfigValidationError(
                f"model route {name}.max_completion_tokens must be a positive integer"
            )
    return ModelRoute(
        model=model.strip(),
        temperature=float(temperature),
        max_completion_tokens=max_tokens,
    )


def parse_model_routing_config(
    raw: Any,
    source: str = "<memory>",
) -> ModelRoutingConfig:
    value = _require_object(raw, "model routing config")
    if value.get("version") != 1:
        raise ConfigValidationError("model routing config.version must be 1")
    default = parse_model_route(value.get("default"), "default")
    roles_raw = _require_object(value.get("roles", {}), "model routing config.roles")
    roles = {
        str(role): parse_model_route(route, str(role))
        for role, route in roles_raw.items()
    }
    return ModelRoutingConfig(
        version=1,
        default=default,
        roles=roles,
        source=source,
    )


def load_model_routing_config(path: str | Path) -> ModelRoutingConfig:
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ConfigValidationError(
            f"cannot read model routing config {path}: {exc}"
        ) from exc
    return parse_model_routing_config(raw, str(path))


def parse_cost_config(raw: Any, source: str = "<memory>") -> CostCalculator:
    value = _require_object(raw, "cost config")
    if value.get("version") != 1:
        raise ConfigValidationError("cost config.version must be 1")
    prices_raw = _require_object(value.get("prices", {}), "cost config.prices")
    prices: dict[str, ModelPrice] = {}
    for model, raw_price in prices_raw.items():
        price_value = _require_object(raw_price, f"cost config.prices.{model}")
        try:
            input_price = float(price_value["input_per_million"])
            output_price = float(price_value["output_per_million"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ConfigValidationError(
                f"cost config.prices.{model} needs numeric "
                "input_per_million and output_per_million"
            ) from exc
        if input_price < 0 or output_price < 0:
            raise ConfigValidationError(
                f"cost config.prices.{model} prices cannot be negative"
            )
        currency = price_value.get("currency", "USD")
        if not isinstance(currency, str) or not currency.strip():
            raise ConfigValidationError(
                f"cost config.prices.{model}.currency must be a non-empty string"
            )
        prices[str(model)] = ModelPrice(
            input_per_million=input_price,
            output_per_million=output_price,
            currency=currency.strip().upper(),
        )
    return CostCalculator(prices, source=source, config_version=1)


def load_cost_config(path: str | Path) -> CostCalculator:
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ConfigValidationError(f"cannot read cost config {path}: {exc}") from exc
    return parse_cost_config(raw, str(path))
