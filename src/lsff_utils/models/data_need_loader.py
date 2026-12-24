"""Read the results of data prep: the CSVs in `0100_data_prep/results/`.

Data prep writes one CSV per data need, at the path that `data_prep.layout.get_output_file`
gives. Every reader of data prep, and every Snakefile of a later stage that lists a CSV as a
rule input, uses this module, so the paths and the file format are handled in one place.

A CSV holds only the dimensions that its value varies by. A coverage that is the same for
every wealth quintile is stored once, with no `wealth_quintile` column. Name the
`dimensions` that a calculation needs, and `load` adds the ones that the CSV lacks.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Literal, get_args

import pandas as pd

from lsff_utils import config_utils, data_processing, paths
from lsff_utils.data_prep import layout

if TYPE_CHECKING:
    from collections.abc import Sequence

# The dimensions that `load` can add to a table
Dimension = Literal["sex", "wealth_quintile", "scenario"]

_AGE_COLUMNS = ("age_start", "age_end")
_SEXES = ["Female", "Male"]


def get_file(name: str, location: str | None = None, vehicle: str | None = None) -> str:
    """Return the absolute path of the CSV that holds a data need.

    Parameters
    ----------
    name
        The full name of the data need, such as `fortifiability` or `consumption.share`.
    location
        The location, in any case, such as `Nigeria`. None for a data need of `global.yaml`.
    vehicle
        The vehicle, such as `wheat`. None for a data need of a location or of `global.yaml`.

    Raises
    ------
    ValueError
        If a vehicle is given without a location.
    """
    inputs_file = layout.get_inputs_file(location, vehicle)
    return str(paths.DATA_PREP_RESULTS_ROOT / layout.get_output_file(name, inputs_file))


def get_files(
    names: Sequence[str], location: str | None = None, vehicle: str | None = None
) -> list[str]:
    """Return the absolute paths of the CSVs that hold several data needs of the same scope.

    The parameters and the errors are the ones of `get_file`.
    """
    return [get_file(name, location, vehicle) for name in names]


def load(
    name: str,
    location: str | None = None,
    vehicle: str | None = None,
    dimensions: Sequence[Dimension] = (),
) -> pd.DataFrame:
    """Load a data need from its CSV.

    Parameters
    ----------
    name, location, vehicle
        The data need, as in `get_file`.
    dimensions
        The names of the dimensions that the table must have: any of `sex`,
        `wealth_quintile` and `scenario`. A value that does not vary by a dimension is
        repeated for each of its entries. The entries of `scenario` are the intervention
        scenarios that the configuration gives for the location and vehicle. By default, the
        table has only the dimensions of the CSV.

    Returns
    -------
        The dimension columns, and `value`. `sex` is `Female` or `Male`, as in GBD data,
        `wealth_quintile` is an integer from 1 to 5, and `age_start` and `age_end` are
        floats.

    Raises
    ------
    FileNotFoundError
        If the CSV does not exist. The message has the name of the data need and the path.
    ValueError
        If a vehicle is given without a location, if `dimensions` has any other name, such
        as `age_start`, if it has `scenario` and no vehicle is given, or if the CSV has one of
        the dimensions with other entries. The message of the last three has the name of the
        data need and the dimension.
    """
    entries = {
        dimension: _get_entries(dimension, name, location, vehicle)
        for dimension in dimensions
    }
    path = Path(get_file(name, location, vehicle))
    if not path.exists():
        raise FileNotFoundError(f"data need '{name}' has no CSV at '{path}'")
    table = pd.read_csv(path)
    if "sex" in table.columns:
        table["sex"] = table["sex"].str.capitalize()
    if "wealth_quintile" in table.columns:
        table["wealth_quintile"] = table["wealth_quintile"].astype(int)
    for column in _AGE_COLUMNS:
        if column in table.columns:
            table[column] = table[column].astype(float)
    # After the conversions, because the entries are compared in the converted form
    for dimension in dimensions:
        table = _expand(table, dimension, entries[dimension], name)
    return table


def _get_entries(
    dimension: Dimension, name: str, location: str | None, vehicle: str | None
) -> Sequence[object]:
    """Every entry of a dimension, in the form that `load` gives.

    Raise ValueError if the dimension has no known entries. `name` is the data need, for the
    message.
    """
    if dimension == "sex":
        return _SEXES
    if dimension == "wealth_quintile":
        return data_processing.WEALTH_QUINTILES
    if dimension == "scenario":
        if location is None or vehicle is None:
            raise ValueError(
                f"data need '{name}': 'scenario' in `dimensions` needs a location and a "
                "vehicle, because the scenarios depend on them."
            )
        return config_utils.get_intervention_scenarios(location.lower(), vehicle)
    # Age groups differ between tables, so there is no list of them to repeat a value over
    raise ValueError(
        f"data need '{name}': '{dimension}' cannot be in `dimensions`. The names can be: "
        f"{', '.join(get_args(Dimension))}."
    )


def _expand(
    table: pd.DataFrame, dimension: Dimension, entries: Sequence[object], name: str
) -> pd.DataFrame:
    """The table with a dimension: each row repeated for every entry, if it lacks it.

    Raise ValueError if the table has the dimension with entries that are not `entries`.
    `name` is the data need, for the message.
    """
    if dimension not in table.columns:
        return table.merge(pd.DataFrame({dimension: list(entries)}), how="cross")
    found = set(table[dimension])
    expected = set(entries)
    if found != expected:
        raise ValueError(
            f"data need '{name}' has different entries for '{dimension}'. It lacks "
            f"{sorted(expected - found, key=str)}, and it has the extra entries "
            f"{sorted(found - expected, key=str)}."
        )
    return table
