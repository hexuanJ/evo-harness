"""Configurable token cost estimation.

Prices are intentionally absent by default.  Provider prices change and copying
stale numbers into a benchmark is worse than reporting `pricing_known=false`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ModelPrice:
    input_per_million: float
    output_per_million: float
    currency: str = "USD"


class CostCalculator:
    """Estimate cost from token usage using exact or prefix model matches."""

    def __init__(
        self,
        prices: dict[str, ModelPrice] | None = None,
        *,
        source: str = "<memory>",
        config_version: int = 1,
    ):
        self.prices = prices or {}
        self.source = source
        self.config_version = config_version

    def price_for(self, model: str) -> ModelPrice | None:
        if model in self.prices:
            return self.prices[model]
        matches = [
            (len(prefix), price)
            for prefix, price in self.prices.items()
            if model.startswith(prefix)
        ]
        if not matches:
            return None
        return sorted(matches, key=lambda item: item[0], reverse=True)[0][1]

    def estimate(self, model: str, usage: dict[str, int]) -> dict[str, Any]:
        price = self.price_for(model)
        if price is None:
            return {
                "amount": 0.0,
                "currency": "USD",
                "pricing_known": False,
                "model": model,
                "price_source": self.source,
                "cost_config_version": self.config_version,
            }
        amount = (
            usage.get("prompt_tokens", 0) / 1_000_000 * price.input_per_million
            + usage.get("completion_tokens", 0)
            / 1_000_000
            * price.output_per_million
        )
        return {
            "amount": round(amount, 8),
                "currency": price.currency,
                "pricing_known": True,
                "model": model,
                "price_source": self.source,
                "cost_config_version": self.config_version,
        }

    @staticmethod
    def add_costs(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
        if left.get("currency", right.get("currency", "USD")) != right.get(
            "currency", left.get("currency", "USD")
        ):
            raise ValueError("cannot aggregate costs in different currencies")
        pricing_known = bool(left.get("pricing_known")) and bool(
            right.get("pricing_known")
        )
        return {
            "amount": round(float(left.get("amount", 0.0)) + float(right.get("amount", 0.0)), 8),
            "currency": right.get("currency", left.get("currency", "USD")),
            "pricing_known": pricing_known,
            "model": left.get("model") if left.get("model") == right.get("model") else "mixed",
            "price_source": left.get("price_source", "<memory>"),
            "cost_config_version": left.get("cost_config_version", 1),
        }
