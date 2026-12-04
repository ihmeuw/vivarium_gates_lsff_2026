import re
from typing import Any, Callable

import pandas as pd
import pytest

from lsff_utils.data_prep import compute_strategies, strategies
from lsff_utils.data_prep.strategies import (
    ComputeStrategyError,
    StrategyRegistry,
    get_registry,
)

QUINTILES = ["1", "2", "3", "4", "5", "total"]


@pytest.fixture
def registry() -> StrategyRegistry:
    """An empty registry, holding only identity."""
    return StrategyRegistry()


def scalar(value: float) -> pd.DataFrame:
    """A parameter table with one value and no dimensions."""
    return pd.DataFrame({"value": [value]})


def by_quintile(values: list[float]) -> pd.DataFrame:
    """A parameter table by wealth quintile, from quintile 1 on."""
    return pd.DataFrame({"wealth_quintile": QUINTILES[: len(values)], "value": values})


# Registration


def test_decorator_records_the_strategy(registry: StrategyRegistry) -> None:
    """The decorator records the strategy's details and leaves the function callable."""

    @registry.compute_strategy(units={"share": "proportion", "mean": "g/day"})
    def two_values(share: float, mean: float) -> dict[str, float]:
        """Share and mean.

        From Example et al. 2024, Table 3.
        """
        return {"share": share, "mean": mean}

    strategy = registry.get("two_values")
    assert strategy.parameters == ("share", "mean")
    assert strategy.units == {"share": "proportion", "mean": "g/day"}
    assert strategy.whole_mapping is False
    assert strategy.summary == "Share and mean."
    assert "Table 3" in strategy.docstring
    assert two_values(0.5, 10.0) == {"share": 0.5, "mean": 10.0}


def test_bare_decorator(registry: StrategyRegistry) -> None:
    """The decorator also works without parentheses."""

    @registry.compute_strategy
    def constant() -> dict[str, float]:
        """A fixed value."""
        return {"value": 1.7}

    assert registry.names() == ["constant", "identity"]


def valid(amount: float) -> dict:
    """Doc."""


def no_docstring(amount: float) -> dict:
    pass


def untyped(amount) -> dict:
    """Doc."""


def no_return_hint(amount: float):
    """Doc."""


def star_args(*amounts: float) -> dict:
    """Doc."""


def star_kwargs(**amounts: float) -> dict:
    """Doc."""


@pytest.mark.parametrize(
    "function, units, message",
    [
        (no_docstring, {"amount": "ratio"}, "needs a docstring"),
        (untyped, {"amount": "ratio"}, "parameters ['amount'] need type hints"),
        (no_return_hint, {"amount": "ratio"}, "return type hint"),
        (star_args, None, "cannot take *amounts"),
        (star_kwargs, None, "cannot take **amounts"),
        (valid, None, "no unit given for parameters ['amount']"),
        (valid, {"amount": "ratio", "other": "ratio"}, "unknown parameters ['other']"),
        (valid, {"amount": "furlongs"}, "unknown units"),
        (strategies.identity, None, "already registered"),
    ],
)
def test_registration_rejects_bad_strategies(
    registry: StrategyRegistry,
    function: Callable[..., Any],
    units: dict[str, str] | None,
    message: str,
) -> None:
    """Registration fails with a message naming the problem, for each bad strategy."""
    with pytest.raises(ComputeStrategyError, match=re.escape(message)):
        registry.register(function, units=units)


# Lookup


def test_unknown_name_lists_known_strategies(registry: StrategyRegistry) -> None:
    """Asking for an unknown strategy lists the ones that exist."""
    with pytest.raises(ComputeStrategyError, match="Known strategies: identity"):
        registry.get("triple")


def test_get_registry_includes_compute_strategies_module() -> None:
    """get_registry returns the shared registry that compute_strategies.py fills."""
    registry = get_registry()
    assert registry is get_registry()
    assert compute_strategies.compute_strategy == registry.compute_strategy


# Calling. Looping over any dimensions and identity are covered in
# test_strategies_properties.py.


@pytest.fixture
def consumer_registry(registry: StrategyRegistry) -> StrategyRegistry:
    """A registry with a per-entry strategy taking share, mean and sd."""

    @registry.compute_strategy(units={"share": "proportion", "mean": "g/day", "sd": "g/day"})
    def consumer_mean(share: float, mean: float, sd: float) -> dict[str, float]:
        """Mean among consumers, and the survey CV."""
        return {"consumer_mean": mean / share, "cv": sd / mean}

    return registry


def test_call_without_whole_mapping(consumer_registry: StrategyRegistry) -> None:
    """Without whole_mapping, the strategy is called once per quintile with floats."""
    result = consumer_registry.call(
        "consumer_mean",
        {
            "share": by_quintile([0.1, 0.2, 0.25, 0.4, 0.5, 0.25]),
            "mean": by_quintile([1.0, 2.0, 3.0, 4.0, 5.0, 3.0]),
            "sd": by_quintile([1.0, 1.0, 1.5, 2.0, 2.5, 1.5]),
        },
    )
    assert list(result.columns) == ["wealth_quintile", "value_name", "value"]
    assert len(result) == 12
    q3 = result[result.wealth_quintile == "3"].set_index("value_name").value
    assert q3.to_dict() == pytest.approx({"consumer_mean": 12.0, "cv": 0.5})


def test_call_whole_mapping(registry: StrategyRegistry) -> None:
    """A whole_mapping strategy is called once with every quintile as a Series, so it can
    use values across quintiles, which a per-entry strategy cannot."""

    @registry.compute_strategy(units={"amount": "g/day"}, whole_mapping=True)
    def share_of_total(amount: pd.Series) -> dict[str, pd.Series]:
        """Each quintile's amount as a share of the total."""
        return {"share": amount / amount.sum()}

    reversed_rows = by_quintile([1, 1, 1, 1, 1, 5]).iloc[::-1]
    result = registry.call("share_of_total", {"amount": reversed_rows})
    assert list(result.columns) == ["wealth_quintile", "value_name", "value"]
    shares = result.set_index("wealth_quintile").value.to_dict()
    assert shares == pytest.approx(dict(zip(QUINTILES, [0.1] * 5 + [0.5])))

    no_dimensions = registry.call("share_of_total", {"amount": scalar(2.0)})
    assert no_dimensions.to_dict("records") == [{"value_name": "share", "value": 1.0}]


# Call errors


@pytest.mark.parametrize(
    "parameters, message",
    [
        ({"share": scalar(0.5)}, "takes parameters"),
        ({"share": scalar(0.5), "mean": by_quintile([1, 2]), "sd": scalar(1)}, "different"),
        ({"share": scalar(0.5), "mean": scalar(1), "sd": pd.DataFrame({"x": [1]})}, "column"),
        (
            {"share": scalar(0.5), "mean": scalar(1), "sd": pd.DataFrame({"value": [1, 2]})},
            "no dimensions but 2 rows",
        ),
        (
            {name: by_quintile([1, 2]).iloc[[0, 0]] for name in ["share", "mean", "sd"]},
            "repeats a dimension entry",
        ),
        (
            {
                "share": by_quintile([1, 2]),
                "mean": by_quintile([1, 2]),
                "sd": by_quintile([1]),
            },
            "same entries",
        ),
    ],
)
def test_call_rejects_bad_parameters(
    consumer_registry: StrategyRegistry, parameters: dict[str, pd.DataFrame], message: str
) -> None:
    """call fails, with a message naming the problem, for each kind of bad parameter table."""
    with pytest.raises(ComputeStrategyError, match=message):
        consumer_registry.call("consumer_mean", parameters)


def test_strategy_returning_different_keys_fails(registry: StrategyRegistry) -> None:
    """A strategy that returns different value names for different entries fails."""

    @registry.compute_strategy(units={"amount": "ratio"})
    def flaky(amount: float) -> dict[str, float]:
        """Different keys for different entries."""
        return {"a": amount} if amount < 1 else {"b": amount}

    with pytest.raises(ComputeStrategyError, match="for one entry"):
        registry.call("flaky", {"amount": by_quintile([0.5, 2.0])})


@pytest.mark.parametrize(
    "returned, message",
    [
        ({"amount": "0.5"}, "non-number"),
        ({"amount": None}, "non-number"),
        ({"amount": True}, "non-number"),
        ({"amount": float("nan")}, "returned nan"),
        ({"amount": float("inf")}, "returned inf"),
        ({}, "non-empty dict of values"),
        ([1.0], "non-empty dict of values"),
    ],
)
def test_strategy_returning_bad_values_fails(
    registry: StrategyRegistry, returned: Any, message: str
) -> None:
    """A per-entry strategy that returns anything but a dict of finite numbers fails."""

    @registry.compute_strategy(units={"amount": "ratio"})
    def broken(amount: float) -> dict[str, float]:
        """Returns a bad value."""
        return returned

    with pytest.raises(ComputeStrategyError, match=message):
        registry.call("broken", {"amount": scalar(1.0)})


@pytest.mark.parametrize(
    "returned, message",
    [
        (lambda amount: {}, "non-empty dict of Series"),
        (lambda amount: {"total": float(amount.sum())}, "must return a Series"),
        (lambda amount: {"share": amount.reset_index(drop=True)}, "indexed by"),
        (lambda amount: {"share": amount.drop("total")}, "every entry"),
        (lambda amount: {"share": amount * float("nan")}, "non-finite"),
    ],
)
def test_whole_mapping_returning_bad_values_fails(
    registry: StrategyRegistry,
    returned: Callable[[pd.Series], Any],
    message: str,
) -> None:
    """A whole_mapping strategy must return a finite Series for every entry of each value."""

    @registry.compute_strategy(units={"amount": "g/day"}, whole_mapping=True)
    def broken(amount: pd.Series) -> dict[str, pd.Series]:
        """Returns a bad value."""
        return returned(amount)

    with pytest.raises(ComputeStrategyError, match=message):
        registry.call("broken", {"amount": by_quintile([1, 2, 3, 4, 5, 3])})
