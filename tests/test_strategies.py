import re
from typing import Any, Callable

import pandas as pd
import pytest

from lsff_utils.data_prep.compute_strategies import ComputeStrategies
from lsff_utils.data_prep.strategies import (
    ComputeStrategyError,
    call,
    compute_strategy,
    get_strategy,
    strategy_names,
)

QUINTILES = ["1", "2", "3", "4", "5", "total"]
CONSUMER_UNITS = {"share": "proportion", "mean": "g/day", "sd": "g/day"}


def scalar(value: float) -> pd.DataFrame:
    """A parameter table with one value and no dimensions."""
    return pd.DataFrame({"value": [value]})


def by_quintile(values: list[float]) -> pd.DataFrame:
    """A parameter table by wealth quintile, from quintile 1 on."""
    return pd.DataFrame({"wealth_quintile": QUINTILES[: len(values)], "value": values})


class ConsumerStrategies:
    """Test strategies: a per-entry strategy and a whole_mapping strategy."""

    def identity(self, **values: float) -> dict[str, float]:
        """Return each parameter unchanged."""
        return dict(values)

    @compute_strategy(units=CONSUMER_UNITS)
    def consumer_mean(self, share: float, mean: float, sd: float) -> dict[str, float]:
        """Mean among consumers, and the survey CV.

        From Example et al. 2024, Table 3.
        """
        return {"consumer_mean": mean / share, "cv": sd / mean}

    @compute_strategy(units={"amount": "g/day"}, whole_mapping=True)
    def share_of_total(self, amount: pd.Series) -> dict[str, pd.Series]:
        """Each quintile's amount as a share of the total."""
        return {"share": amount / amount.sum()}

    @compute_strategy(units={"compliance": "proportion"})
    def halved(self, compliance: float) -> float:
        """Half the compliance, as the data need's single value."""
        return compliance / 2

    @compute_strategy(units={"amount": "g/day"}, whole_mapping=True)
    def share_series(self, amount: pd.Series) -> pd.Series:
        """Each quintile's amount as a share of the total, as the single value."""
        return amount / amount.sum()

    @compute_strategy(units={"share": "proportion"})
    def missing_unit(self, share: float, mean: float) -> dict[str, float]:
        """A strategy whose decorator leaves out a unit."""
        return {"value": share * mean}


def consumer_call(
    name: str, parameters: dict[str, pd.DataFrame], units: dict[str, str], **kwargs: Any
) -> pd.DataFrame:
    """Call a strategy from ConsumerStrategies."""
    return call(name, parameters, units, strategies=ConsumerStrategies, **kwargs)


# Lookup


def test_get_strategy_describes_the_strategy() -> None:
    """get_strategy gives the strategy's parameters, units, whole_mapping and docstring."""
    strategy = get_strategy("consumer_mean", ConsumerStrategies)
    assert strategy.parameters == ("share", "mean", "sd")
    assert strategy.units == CONSUMER_UNITS
    assert strategy.whole_mapping is False
    assert strategy.summary == "Mean among consumers, and the survey CV."
    assert "Table 3" in strategy.docstring
    assert get_strategy("share_of_total", ConsumerStrategies).whole_mapping is True


def test_identity_takes_any_parameters() -> None:
    """identity has no fixed parameters and no units of its own."""
    strategy = get_strategy("identity")
    assert strategy.parameters == ()
    assert strategy.units == {}


def test_strategy_names_are_the_public_names() -> None:
    """Every public name on the class is a strategy. Private names are not."""
    assert strategy_names(ConsumerStrategies) == [
        "consumer_mean",
        "halved",
        "identity",
        "missing_unit",
        "share_of_total",
        "share_series",
    ]
    assert "identity" in strategy_names()


@pytest.mark.parametrize("name", ["triple", "__doc__", "__init__"])
def test_unknown_name_lists_known_strategies(name: str) -> None:
    """Asking for an unknown or private name lists the strategies that exist."""
    with pytest.raises(
        ComputeStrategyError, match="Known strategies: consumer_mean, halved, identity"
    ):
        get_strategy(name, ConsumerStrategies)


def test_default_strategies_are_compute_strategies() -> None:
    """Without a class, the strategies come from ComputeStrategies."""
    assert isinstance(
        getattr(get_strategy("identity").function, "__self__"), ComputeStrategies
    )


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
    result = call("identity", {"share": scalar(0.25)}, {"share": "proportion"})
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
        ({"share": "proportion", "mean": "g/day"}, 0.5, "units given for"),
        ({**CONSUMER_UNITS, "share": "furlongs"}, 0.5, "unknown unit 'furlongs'"),
        ({**CONSUMER_UNITS, "mean": "%"}, 0.5, "cannot convert % to g/day"),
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


def test_strategy_missing_a_unit_fails_when_called() -> None:
    """A strategy whose decorator leaves out a parameter's unit fails when it is called."""
    parameters = {"share": scalar(0.5), "mean": scalar(1.0)}
    with pytest.raises(
        ComputeStrategyError, match=re.escape("no unit for parameters ['mean']")
    ):
        consumer_call("missing_unit", parameters, {"share": "proportion", "mean": "g/day"})


@pytest.mark.parametrize(
    "unit, value, message",
    [
        ("%", 25.0, "does not convert units, so {'share': '%'} must be given in one of"),
        ("proportion", 25.0, "out of range for proportion"),
        ("furlongs", 0.5, "{'share': 'furlongs'} must be given in one of"),
    ],
)
def test_identity_rejects_units_it_would_have_to_convert(
    unit: str, value: float, message: str
) -> None:
    """identity takes only final units, and range-checks the values in them."""
    with pytest.raises(ComputeStrategyError, match=re.escape(message)):
        call("identity", {"share": scalar(value)}, {"share": unit})


def test_strategy_returning_different_keys_fails() -> None:
    """A strategy that returns different value names for different entries fails."""

    class Flaky:
        """A strategy that returns different keys for different entries."""

        @compute_strategy(units={"amount": "ratio"})
        def flaky(self, amount: float) -> dict[str, float]:
            """Different keys for different entries."""
            return {"a": amount} if amount < 1 else {"b": amount}

    with pytest.raises(ComputeStrategyError, match="for one entry"):
        call(
            "flaky",
            {"amount": by_quintile([0.5, 2.0])},
            {"amount": "ratio"},
            strategies=Flaky,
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

    class Broken:
        """A strategy that returns a bad value."""

        @compute_strategy(units={"amount": "ratio"})
        def broken(self, amount: float) -> dict[str, float]:
            """Returns a bad value."""
            return returned  # type: ignore[no-any-return]

    with pytest.raises(ComputeStrategyError, match=message):
        call("broken", {"amount": scalar(1.0)}, {"amount": "ratio"}, strategies=Broken)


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

    class Broken:
        """A whole_mapping strategy that returns a bad value."""

        @compute_strategy(units={"amount": "g/day"}, whole_mapping=True)
        def broken(self, amount: pd.Series) -> dict[str, pd.Series]:
            """Returns a bad value."""
            return returned(amount)  # type: ignore[no-any-return]

    with pytest.raises(ComputeStrategyError, match=message):
        call(
            "broken",
            {"amount": by_quintile([1, 2, 3, 4, 5, 3])},
            {"amount": "g/day"},
            strategies=Broken,
        )
