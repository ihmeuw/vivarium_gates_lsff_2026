from __future__ import annotations

import itertools
from typing import TYPE_CHECKING

import pandas as pd
from hypothesis import given
from hypothesis import strategies as gen

from lsff_utils.data_prep.compute import strategies
from lsff_utils.data_prep.compute.strategies import (
    CONVERSIONS,
    Strategy,
    StrategyRegistry,
    compute_strategy,
)
from tests.conftest import make_parameters

if TYPE_CHECKING:
    import random as random_module
    from typing import Sequence

DIMENSIONS = ["wealth_quintile", "sex", "scenario"]
finite_values = gen.floats(min_value=-1e6, max_value=1e6, allow_nan=False)
positive_values = gen.floats(min_value=1e-3, max_value=1e6, allow_nan=False)

DrawnTables = tuple[list[str], dict[str, pd.DataFrame]]
CONSUMER_UNITS = {"share": "ratio", "mean": "g/day"}


@gen.composite
def entries(draw: gen.DrawFn) -> tuple[list[str], pd.DataFrame]:
    """Dimension columns and every combination of their entries."""
    dimensions = draw(gen.lists(gen.sampled_from(DIMENSIONS), unique=True, max_size=2))
    labels = gen.text(alphabet="abcdefgh12345", min_size=1, max_size=6)
    per_dimension = [
        draw(gen.lists(labels, unique=True, min_size=1, max_size=4)) for _ in dimensions
    ]
    combinations = list(itertools.product(*per_dimension))
    return (
        sorted(dimensions),
        pd.DataFrame(combinations, columns=dimensions)[sorted(dimensions)],
    )


@gen.composite
def parameter_tables(
    draw: gen.DrawFn,
    names: Sequence[str],
    values: gen.SearchStrategy[float] = finite_values,
) -> DrawnTables:
    """The dimensions, and one table per name with the same entries and drawn values."""
    dimensions, grid = draw(entries())
    tables = {}
    for name in names:
        table = grid.copy()
        table["value"] = draw(gen.lists(values, min_size=len(grid), max_size=len(grid)))
        tables[name] = table
    return dimensions, tables


@given(
    gen.lists(
        gen.sampled_from(["value", "share", "mean", "sd"]), unique=True, min_size=1
    ).flatmap(lambda names: parameter_tables(names))
)
def test_identity_returns_every_input_unchanged(drawn: DrawnTables) -> None:
    """identity returns every parameter's table unchanged, with any dimensions."""
    dimensions, tables = drawn
    units = {name: "ratio" for name in tables}
    result = StrategyRegistry().get_strategy("identity").call(make_parameters(tables, units))

    assert list(result.columns) == [*dimensions, "value_name", "value"]
    assert len(result) == len(next(iter(tables.values()))) * len(tables)
    for name, table in tables.items():
        returned = result[result.value_name == name].drop(columns="value_name")
        pd.testing.assert_frame_equal(
            _sorted(returned, dimensions), _sorted(table, dimensions), check_dtype=False
        )


def _sorted(frame: pd.DataFrame, dimensions: list[str]) -> pd.DataFrame:
    """The frame sorted by its dimensions, with a fresh index."""
    if dimensions:
        frame = frame.sort_values(dimensions)
    return frame.reset_index(drop=True)


@compute_strategy(units=CONSUMER_UNITS)
def consumer_mean(share: float, mean: float) -> dict[str, float]:
    """Mean among consumers, and the share."""
    return {"consumer_mean": mean / share, "share": share}


def _consumer_mean(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Call consumer_mean."""
    return Strategy.from_function("consumer_mean", consumer_mean).call(
        make_parameters(tables, CONSUMER_UNITS)
    )


@given(parameter_tables(["share", "mean"], values=positive_values), gen.randoms())
def test_result_does_not_depend_on_row_order(
    drawn: DrawnTables, random: random_module.Random
) -> None:
    """Shuffling the rows and columns of the parameter tables does not change the result."""
    dimensions, tables = drawn
    shuffled = {
        name: table.sample(frac=1, random_state=random.randint(0, 2**31)).sample(
            frac=1, axis="columns", random_state=random.randint(0, 2**31)
        )
        for name, table in tables.items()
    }

    first = _consumer_mean(tables)
    second = _consumer_mean(shuffled)
    pd.testing.assert_frame_equal(first, second)


@given(parameter_tables(["share", "mean"], values=positive_values))
def test_each_entry_is_computed_from_its_own_row(drawn: DrawnTables) -> None:
    """Each entry's result is computed from that entry's values, not another entry's."""
    dimensions, tables = drawn
    result = _consumer_mean(tables)

    assert len(result) == 2 * len(tables["share"])
    merged = (
        tables["share"].merge(tables["mean"], on=dimensions, suffixes=("_share", "_mean"))
        if dimensions
        else pd.concat(
            [tables["share"].add_suffix("_share"), tables["mean"].add_suffix("_mean")], axis=1
        )
    )
    consumer = result[result.value_name == "consumer_mean"]
    if dimensions:
        consumer = consumer.merge(merged, on=dimensions)
    else:
        consumer = pd.concat([consumer.reset_index(drop=True), merged], axis=1)
    assert (consumer.value == consumer.value_mean / consumer.value_share).all()


@given(
    gen.sampled_from(sorted(CONVERSIONS)),
    gen.lists(gen.floats(min_value=0, max_value=100), min_size=1, max_size=5),
)
def test_convert_multiplies_by_the_factor(pair: tuple[str, str], values: list[float]) -> None:
    """Each conversion multiplies every value by its factor. The same unit is a no-op."""
    given_unit, expected_unit = pair
    converted = strategies._convert(
        pd.DataFrame({"value": values}), given_unit, expected_unit, "test"
    )
    assert converted.value.tolist() == [value * CONVERSIONS[pair] for value in values]
    unchanged = strategies._convert(converted, expected_unit, expected_unit, "test")
    pd.testing.assert_frame_equal(unchanged, converted)
