import itertools

import pandas as pd
from hypothesis import given
from hypothesis import strategies as gen

from lsff_utils.data_prep.strategies import StrategyRegistry

DIMENSIONS = ["wealth_quintile", "sex", "scenario"]
finite_values = gen.floats(min_value=-1e6, max_value=1e6, allow_nan=False)
positive_values = gen.floats(min_value=1e-3, max_value=1e6, allow_nan=False)


@gen.composite
def entries(draw):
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
def parameter_tables(draw, names, values=finite_values):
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
def test_identity_returns_every_input_unchanged(drawn):
    dimensions, tables = drawn
    result = StrategyRegistry().call("identity", tables)

    assert list(result.columns) == [*dimensions, "value_name", "value"]
    assert len(result) == len(next(iter(tables.values()))) * len(tables)
    for name, table in tables.items():
        returned = result[result.value_name == name].drop(columns="value_name")
        pd.testing.assert_frame_equal(
            _sorted(returned, dimensions), _sorted(table, dimensions), check_dtype=False
        )


def _sorted(frame, dimensions):
    if dimensions:
        frame = frame.sort_values(dimensions)
    return frame.reset_index(drop=True)


def _consumer_registry():
    registry = StrategyRegistry()

    @registry.compute_strategy(units={"share": "proportion", "mean": "g/day"})
    def consumer_mean(share: float, mean: float) -> dict[str, float]:
        """Mean among consumers, and the share."""
        return {"consumer_mean": mean / share, "share": share}

    return registry


@given(parameter_tables(["share", "mean"], values=positive_values), gen.randoms())
def test_result_does_not_depend_on_row_order(drawn, random):
    dimensions, tables = drawn
    registry = _consumer_registry()
    shuffled = {
        name: table.sample(frac=1, random_state=random.randint(0, 2**31)).sample(
            frac=1, axis="columns", random_state=random.randint(0, 2**31)
        )
        for name, table in tables.items()
    }

    first = registry.call("consumer_mean", tables)
    second = registry.call("consumer_mean", shuffled)
    pd.testing.assert_frame_equal(first, second)


@given(parameter_tables(["share", "mean"], values=positive_values))
def test_each_entry_is_computed_from_its_own_row(drawn):
    dimensions, tables = drawn
    result = _consumer_registry().call("consumer_mean", tables)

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
