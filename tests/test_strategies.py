from __future__ import annotations

import re
import types
from typing import TYPE_CHECKING
from unittest import mock

import pandas as pd
import pytest

from lsff_utils.data_prep.strategies import (
    ComputeStrategyError,
    Strategy,
    StrategyRegistry,
    compute_strategy,
)
from tests.conftest import make_parameters

if TYPE_CHECKING:
    from typing import Any, Callable

    from lsff_utils.data_prep.strategies import StrategyFunction

QUINTILES = ["1", "2", "3", "4", "5", "total"]
CONSUMER_UNITS = {"share": "proportion", "mean": "g/day", "sd": "g/day"}


def scalar(value: float) -> pd.DataFrame:
    """A parameter table with one value and no dimensions."""
    return pd.DataFrame({"value": [value]})


def by_quintile(values: list[float]) -> pd.DataFrame:
    """A parameter table by wealth quintile, from quintile 1 on."""
    return pd.DataFrame({"wealth_quintile": QUINTILES[: len(values)], "value": values})


def identity(**values: float) -> dict[str, float]:
    """Return each parameter unchanged."""
    return dict(values)


@compute_strategy(units=CONSUMER_UNITS)
def consumer_mean(share: float, mean: float, sd: float) -> dict[str, float]:
    """Mean among consumers, and the survey CV.

    From Example et al. 2024, Table 3.
    """
    return {"consumer_mean": mean / share, "cv": sd / mean}


@compute_strategy(units={"amount": "g/day"}, whole_mapping=True)
def share_of_total(amount: pd.Series) -> dict[str, pd.Series]:
    """Each quintile's amount as a share of the total."""
    return {"share": amount / amount.sum()}


@compute_strategy(units={"compliance": "proportion"})
def halved(compliance: float) -> float:
    """Half the compliance, as the data need's single value."""
    return compliance / 2


@compute_strategy(units={"amount": "g/day"}, whole_mapping=True)
def share_series(amount: pd.Series) -> pd.Series:
    """Each quintile's amount as a share of the total, as the single value."""
    return amount / amount.sum()


@compute_strategy(units={"share": "proportion"})
def missing_unit(share: float, mean: float) -> dict[str, float]:
    """A strategy whose decorator leaves out a unit."""
    return {"value": share * mean}


_CONSUMER_FUNCTIONS: list[StrategyFunction] = [
    identity,
    consumer_mean,
    share_of_total,
    halved,
    share_series,
    missing_unit,
]
CONSUMER_STRATEGIES: dict[str, StrategyFunction] = {
    function.__name__: function for function in _CONSUMER_FUNCTIONS
}
REGISTRY = StrategyRegistry()


def consumer_call(
    name: str, parameters: dict[str, pd.DataFrame], units: dict[str, str]
) -> pd.DataFrame:
    """Call a strategy from CONSUMER_STRATEGIES."""
    return Strategy.from_function(name, CONSUMER_STRATEGIES[name]).call(
        make_parameters(parameters, units)
    )


# Lookup


def test_from_function_describes_the_strategy() -> None:
    """from_function gives the strategy's parameters, units, whole_mapping and docstring."""
    strategy = Strategy.from_function("consumer_mean", consumer_mean)
    assert strategy.parameter_names == ["share", "mean", "sd"]
    assert strategy.units == CONSUMER_UNITS
    assert strategy.whole_mapping is False
    assert strategy.summary == "Mean among consumers, and the survey CV."
    assert "Table 3" in strategy.docstring
    assert Strategy.from_function("share_of_total", share_of_total).whole_mapping is True


def test_from_function_uses_the_name_it_is_given() -> None:
    """The name of a strategy is the name it is registered under, not `__name__`."""
    assert Strategy.from_function("another_name", consumer_mean).name == "another_name"


def test_each_strategy_is_registered_under_its_name() -> None:
    """The name of each strategy is its key in the registry."""
    for name in REGISTRY.get_strategy_names():
        assert REGISTRY.get_strategy(name).name == name


def test_identity_takes_any_parameters() -> None:
    """identity has no fixed parameters and no units of its own."""
    strategy = REGISTRY.get_strategy("identity")
    assert strategy.parameter_names == []
    assert strategy.units == {}


def test_compute_strategies_are_the_module_public_functions() -> None:
    """A module's strategies are the public functions it defines, not ones it imports."""
    module = types.ModuleType("example_strategies")
    exec(
        "from os.path import join\n"
        "from lsff_utils.data_prep.strategies import compute_strategy\n"
        "@compute_strategy(units={'amount': 'g/day'})\n"
        "def doubled(amount): return 2 * amount\n"
        "def _helper(amount): return amount\n"
        "LIMIT = 3\n",
        vars(module),
    )
    with mock.patch("lsff_utils.data_prep.compute_strategies", module):
        assert StrategyRegistry().get_strategy_names() == ["doubled"]
    assert REGISTRY.get_strategy_names() == [
        "assumed_cv_consumer_sd",
        "consumer_sd",
        "gf_baseline_share",
        "government_rice_baseline_coverage",
        "government_rice_fortifiability",
        "identity",
        "purchased_baseline_coverage",
        "purchased_fortifiability",
        "purchased_gf_baseline_coverage",
        "scale_to_gf_total",
        "sqrt_compliance",
    ]


# Calling. Looping over any dimensions and identity are covered in
# test_strategies_properties.py.


def test_call_without_whole_mapping() -> None:
    """Without whole_mapping, the strategy is called once per quintile with floats."""
    result = consumer_call(
        "consumer_mean",
        {
            "share": by_quintile([0.1, 0.2, 0.25, 0.4, 0.5, 0.25]),
            "mean": by_quintile([1.0, 2.0, 3.0, 4.0, 5.0, 3.0]),
            "sd": by_quintile([1.0, 1.0, 1.5, 2.0, 2.5, 1.5]),
        },
        CONSUMER_UNITS,
    )
    assert list(result.columns) == ["wealth_quintile", "value_name", "value"]
    assert len(result) == 12
    q3 = result[result.wealth_quintile == "3"].set_index("value_name").value
    assert q3.to_dict() == pytest.approx({"consumer_mean": 12.0, "cv": 0.5})


def test_call_converts_units_before_calling() -> None:
    """A share given in % is converted to a proportion before the strategy sees it."""
    result = consumer_call(
        "consumer_mean",
        {
            "share": by_quintile([10.0, 20.0, 25.0, 40.0, 50.0, 25.0]),
            "mean": by_quintile([1.0, 2.0, 3.0, 4.0, 5.0, 3.0]),
            "sd": by_quintile([1.0, 1.0, 1.5, 2.0, 2.5, 1.5]),
        },
        {**CONSUMER_UNITS, "share": "%"},
    )
    q3 = result[result.wealth_quintile == "3"].set_index("value_name").value
    assert q3.to_dict() == pytest.approx({"consumer_mean": 12.0, "cv": 0.5})


def test_identity_does_not_convert_units() -> None:
    """identity returns its values unchanged and range-checks them in their given unit."""
    result = REGISTRY.get_strategy("identity").call(
        make_parameters({"share": scalar(0.25)}, {"share": "proportion"})
    )
    assert result.to_dict("records") == [{"value_name": "share", "value": 0.25}]


def test_call_whole_mapping() -> None:
    """A whole_mapping strategy is called once with every quintile as a Series, so it can
    use values across quintiles, which a per-entry strategy cannot."""
    reversed_rows = by_quintile([1, 1, 1, 1, 1, 5]).iloc[::-1]
    result = consumer_call("share_of_total", {"amount": reversed_rows}, {"amount": "g/day"})
    assert list(result.columns) == ["wealth_quintile", "value_name", "value"]
    shares = result.set_index("wealth_quintile").value.to_dict()
    assert shares == pytest.approx(dict(zip(QUINTILES, [0.1] * 5 + [0.5])))

    no_dimensions = consumer_call(
        "share_of_total", {"amount": scalar(2.0)}, {"amount": "g/day"}
    )
    assert no_dimensions.to_dict("records") == [{"value_name": "share", "value": 1.0}]


def test_bare_number_is_the_value() -> None:
    """A per-entry strategy that returns a number gives the data need's `value`."""
    result = consumer_call(
        "halved", {"compliance": by_quintile([0.2, 0.4])}, {"compliance": "%"}
    )
    assert result.to_dict("records") == [
        {"wealth_quintile": "1", "value_name": "value", "value": pytest.approx(0.001)},
        {"wealth_quintile": "2", "value_name": "value", "value": pytest.approx(0.002)},
    ]


def test_bare_series_is_the_value() -> None:
    """A whole_mapping strategy that returns a Series gives the data need's `value`."""
    result = consumer_call(
        "share_series", {"amount": by_quintile([1, 1, 1, 1, 1, 5])}, {"amount": "g/day"}
    )
    assert set(result.value_name) == {"value"}
    shares = result.set_index("wealth_quintile").value.to_dict()
    assert shares == pytest.approx(dict(zip(QUINTILES, [0.1] * 5 + [0.5])))


# Call errors


@pytest.mark.parametrize(
    "parameters, message",
    [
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
                "share": by_quintile([0.1, 0.2]),
                "mean": by_quintile([1, 2]),
                "sd": by_quintile([1]),
            },
            "same entries",
        ),
    ],
)
def test_call_rejects_bad_parameters(
    parameters: dict[str, pd.DataFrame], message: str
) -> None:
    """call fails, with a message naming the problem, for each kind of bad parameter table."""
    units = {name: CONSUMER_UNITS[name] for name in parameters}
    with pytest.raises(ComputeStrategyError, match=message):
        consumer_call("consumer_mean", parameters, units)


@pytest.mark.parametrize(
    "units, share, message",
    [
        ({**CONSUMER_UNITS, "share": "%"}, 150.0, "out of range for proportion"),
        (CONSUMER_UNITS, -0.5, "out of range for proportion"),
    ],
)
def test_call_rejects_bad_units(units: dict[str, str], share: float, message: str) -> None:
    """call fails, with a message naming the problem, for each kind of bad unit or range."""
    parameters = {"share": scalar(share), "mean": scalar(1.0), "sd": scalar(1.0)}
    with pytest.raises(ComputeStrategyError, match=re.escape(message)):
        consumer_call("consumer_mean", parameters, units)


def test_negative_g_per_day_is_out_of_range() -> None:
    """A g/day parameter must be 0 or more."""
    parameters = {"share": scalar(0.5), "mean": scalar(1.0), "sd": scalar(-1.0)}
    with pytest.raises(ComputeStrategyError, match=re.escape("(0 or more)")):
        consumer_call("consumer_mean", parameters, CONSUMER_UNITS)


def test_strategy_with_an_unknown_unit_fails_when_built() -> None:
    """A strategy whose decorator gives a unit that is not in UNITS fails when it is built."""

    @compute_strategy(units={"share": "proportion", "mean": "mg/day"})
    def bad_unit(share: float, mean: float) -> float:
        return share * mean

    with pytest.raises(
        ComputeStrategyError,
        match=re.escape("gives units {'mean': 'mg/day'} that are not in"),
    ):
        Strategy.from_function("bad_unit", bad_unit)


def test_strategy_missing_a_unit_fails_when_built() -> None:
    """A strategy whose decorator leaves out a parameter's unit fails when it is built."""
    with pytest.raises(
        ComputeStrategyError, match=re.escape("no unit for parameters ['mean']")
    ):
        Strategy.from_function("missing_unit", missing_unit)


def test_identity_range_checks_its_values() -> None:
    """identity range-checks the values in the unit they are given in."""
    with pytest.raises(ComputeStrategyError, match="out of range for proportion"):
        REGISTRY.get_strategy("identity").call(
            make_parameters({"share": scalar(25.0)}, {"share": "proportion"})
        )


def test_strategy_returning_different_keys_fails() -> None:
    """A strategy that returns different value names for different entries fails."""

    @compute_strategy(units={"amount": "ratio"})
    def flaky(amount: float) -> dict[str, float]:
        """Different keys for different entries."""
        return {"a": amount} if amount < 1 else {"b": amount}

    with pytest.raises(ComputeStrategyError, match="for one entry"):
        Strategy.from_function("flaky", flaky).call(
            make_parameters({"amount": by_quintile([0.5, 2.0])}, {"amount": "ratio"})
        )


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
def test_strategy_returning_bad_values_fails(returned: Any, message: str) -> None:
    """A per-entry strategy that returns anything but a dict of finite numbers fails."""

    @compute_strategy(units={"amount": "ratio"})
    def broken(amount: float) -> dict[str, float]:
        """Returns a bad value."""
        return returned  # type: ignore[no-any-return]

    with pytest.raises(ComputeStrategyError, match=message):
        Strategy.from_function("broken", broken).call(
            make_parameters({"amount": scalar(1.0)}, {"amount": "ratio"})
        )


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
    returned: Callable[[pd.Series], Any], message: str
) -> None:
    """A whole_mapping strategy must return a finite Series for every entry of each value."""

    @compute_strategy(units={"amount": "g/day"}, whole_mapping=True)
    def broken(amount: pd.Series) -> dict[str, pd.Series]:
        """Returns a bad value."""
        return returned(amount)  # type: ignore[no-any-return]

    with pytest.raises(ComputeStrategyError, match=message):
        Strategy.from_function("broken", broken).call(
            make_parameters({"amount": by_quintile([1, 2, 3, 4, 5, 3])}, {"amount": "g/day"})
        )
