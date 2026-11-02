from evo_harness.costs import CostCalculator, ModelPrice


def test_exact_and_prefix_pricing():
    calculator = CostCalculator(
        {
            "deepseek-flash": ModelPrice(1.0, 2.0),
            "deepseek": ModelPrice(3.0, 4.0),
        }
    )
    assert calculator.price_for("deepseek-flash").input_per_million == 1.0
    assert calculator.price_for("deepseek-v4-pro").input_per_million == 3.0


def test_unknown_price_is_explicitly_not_known():
    cost = CostCalculator().estimate("unknown-model", {"prompt_tokens": 1_000})
    assert cost["pricing_known"] is False
    assert cost["amount"] == 0.0


def test_estimate_and_add_costs():
    calculator = CostCalculator(
        {"flash": ModelPrice(input_per_million=1_000, output_per_million=2_000)}
    )
    cost = calculator.estimate(
        "flash",
        {"prompt_tokens": 1_000_000, "completion_tokens": 500_000},
    )
    assert cost["amount"] == 2000.0
    assert cost["pricing_known"] is True

    total = CostCalculator.add_costs(cost, cost)
    assert total["amount"] == 4000.0
    assert total["model"] == "flash"


def test_mixed_currency_is_rejected():
    left = {"amount": 1.0, "currency": "USD", "pricing_known": True, "model": "a"}
    right = {"amount": 1.0, "currency": "CNY", "pricing_known": True, "model": "a"}
    try:
        CostCalculator.add_costs(left, right)
    except ValueError as exc:
        assert "different currencies" in str(exc)
    else:
        raise AssertionError("expected ValueError")
