"""Tests of computing and writing the data needs of an inputs file."""

import pandas as pd
import pytest

from lsff_utils.data_prep.data_need import DataNeed
from lsff_utils.data_prep.inputs import DataNeedKind, InputDataNeed
from lsff_utils.data_prep.strategies import ComputeStrategyError, StrategyRegistry
from tests.conftest import make_parameters

ARM_FILE = "nigeria/wheat.yaml"
FORTIFIABILITY = DataNeedKind(short_name="fortifiability", unit="proportion")
QUINTILES = ["1", "2", "3", "4", "5"]


def make_data_need(compute_strategy="identity", **tables):
    """A resolved data need, with a parameter in `proportion` for each table."""
    need = InputDataNeed(
        name="fortifiability",
        kind=FORTIFIABILITY,
        compute_strategy=StrategyRegistry().get_strategy(compute_strategy),
        parameter_references={},
        path=ARM_FILE,
        line=1,
        reason="A test value",
        decider="research team",
        date_of_decision="2026-10-01",
        sources={},
    )
    need.parameters = make_parameters(tables, {name: "proportion" for name in tables})
    return need


def make_number(value):
    """The table of one number."""
    return pd.DataFrame({"value": [value]})


def make_quintile_table(values):
    """The table of one value for each wealth quintile."""
    return pd.DataFrame({"wealth_quintile": QUINTILES, "value": values})


def list_files(directory):
    """The path of every file in a directory, relative to it. Empty if it does not exist."""
    return {
        path.relative_to(directory).as_posix()
        for path in directory.rglob("*")
        if path.is_file()
    }


def test_data_need_table_has_its_dimensions_and_value():
    """A computed table has the parameters' dimensions and `value`, with no `value_name`, sorted by the dimensions."""
    # The columns and the rows are not in the order of the outputs
    table = pd.DataFrame(
        {
            "wealth_quintile": ["2", "1", "2", "1"],
            "sex": ["male", "male", "female", "female"],
            "value": [0.4, 0.3, 0.2, 0.1],
        }
    )
    need = make_data_need(value=table)
    need.compute()
    expected = pd.DataFrame(
        {
            "sex": ["female", "female", "male", "male"],
            "wealth_quintile": ["1", "2", "1", "2"],
            "value": [0.1, 0.2, 0.3, 0.4],
        }
    )
    pd.testing.assert_frame_equal(need.table, expected)


def test_data_need_with_no_dimensions_is_one_row():
    """A single number gives a table with one row and the column `value`."""
    need = make_data_need(value=make_number(0.9))
    need.compute()
    pd.testing.assert_frame_equal(need.table, make_number(0.9))


def test_strategy_that_gives_several_values_raises():
    """The error names the data need and its inputs file."""
    # Identity gives a value for each of its parameters
    need = make_data_need(value=make_number(0.9), other=make_number(0.1))
    with pytest.raises(ComputeStrategyError) as error:
        need.compute()
    assert "fortifiability" in str(error.value)
    assert ARM_FILE in str(error.value)


def test_strategy_that_gives_one_value_with_another_name_raises():
    """One value that is not named `value` raises ComputeStrategyError."""
    need = make_data_need(coverage=make_number(0.9))
    with pytest.raises(ComputeStrategyError) as error:
        need.compute()
    assert "fortifiability" in str(error.value)
    assert ARM_FILE in str(error.value)


def test_strategy_that_fails_raises_with_the_data_need_and_its_file():
    """A strategy that divides by a share of 0 raises an error that names the data need and its inputs file."""
    need = make_data_need(
        compute_strategy="assumed_cv_consumer_sd",
        share=make_number(0.0),
        mean=make_number(1.0),
        cv=make_number(1.0),
    )
    need.parameters = make_parameters(
        {name: parameter.table for name, parameter in need.parameters.items()},
        {"share": "proportion", "mean": "g/day", "cv": "ratio"},
    )
    with pytest.raises(ComputeStrategyError) as error:
        need.compute()
    assert "fortifiability" in str(error.value)
    assert ARM_FILE in str(error.value)


def test_data_need_writes_its_table_to_its_own_path(tmp_path):
    """`to_csv` makes the directories, and the CSV reads back as the table."""
    table = make_quintile_table([0.5, 0.6, 0.7, 0.8, 0.9])
    DataNeed("consumption.share", ARM_FILE, table).to_csv(tmp_path / "results")
    assert list_files(tmp_path / "results") == {"consumption/share/nigeria/wheat.csv"}
    path = tmp_path / "results/consumption/share/nigeria/wheat.csv"
    written = pd.read_csv(path, dtype={"wealth_quintile": str})
    pd.testing.assert_frame_equal(written, table)


def test_data_need_that_is_not_computed_has_no_table(tmp_path):
    """Reading or writing the table before `compute` raises an error that names the data need."""
    need = make_data_need(value=make_number(0.9))
    with pytest.raises(RuntimeError, match="'fortifiability' in nigeria/wheat.yaml is not"):
        need.table
    with pytest.raises(RuntimeError, match="not computed yet"):
        need.to_csv(tmp_path / "results")
    assert list_files(tmp_path / "results") == set()
