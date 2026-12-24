"""Read the results of data prep: the CSVs in `0100_data_prep/results/`.

Data prep writes one CSV per data need, at the path that `data_prep.layout.get_output_file`
gives. Every reader of data prep, and every Snakefile of a later stage that lists a CSV as a
rule input, uses this module, so the paths and the file format are handled in one place.

A CSV holds only the dimensions that its value varies by. A coverage that is the same for
every wealth quintile is stored once, with no `wealth_quintile` column. Use `expand` to give
a table the dimension that a calculation needs.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pandas as pd

from lsff_utils import paths
from lsff_utils.data_prep import arms, layout
from lsff_utils.data_prep.inputs import input_data_need
from lsff_utils.data_prep.layout import Scope

if TYPE_CHECKING:
    from collections.abc import Sequence

_RESULTS_DIR = paths.DATA_PREP_RESULTS_ROOT.relative_to(paths.REPO_ROOT).as_posix()
_AGE_COLUMNS = ("age_start", "age_end")


def get_files(
    name: str, location: str | None = None, vehicle: str | None = None
) -> list[str]:
    """Return the CSVs that hold a data need, relative to the repository root.

    Most data needs have one CSV. `consumption.mean` and `consumption.sd` have two for an arm
    that also requires `u5_consumption`, such as `nigeria/wheat`: the ages from 5 years, and
    then the ages under 5.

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
    if location is None:
        if vehicle is not None:
            raise ValueError(
                f"data need '{name}': vehicle '{vehicle}' is given without a location"
            )
        scope = Scope.GLOBAL
    else:
        location = location.lower()
        scope = Scope.LOCATION if vehicle is None else Scope.ARM
    inputs_file = layout.FILE_TEMPLATES[scope].format(location=location, vehicle=vehicle)
    names = [name]
    # The names of the under-5 kinds are `u5_consumption.mean` and `u5_consumption.sd`
    under_5_name = f"u5_{name}"
    if (
        location is not None
        and vehicle is not None
        and _is_required(under_5_name, location, vehicle)
    ):
        names.append(under_5_name)
    return [f"{_RESULTS_DIR}/{layout.get_output_file(name, inputs_file)}" for name in names]


def load(name: str, location: str | None = None, vehicle: str | None = None) -> pd.DataFrame:
    """Load a data need from its CSVs. The parameters are the ones of `get_files`.

    Returns
    -------
        The dimension columns that the value varies by, and `value`. `sex` is `Female` or
        `Male`, as in GBD data, `wealth_quintile` is an integer from 1 to 5, and `age_start`
        and `age_end` are floats. A data need with two CSVs gives one table with the rows of
        both.

    Raises
    ------
    FileNotFoundError
        If a CSV does not exist. The message has the name of the data need and the path.
    ValueError
        If a vehicle is given without a location, or if two CSVs of the data need have
        different dimensions.
    """
    tables = []
    for file in get_files(name, location, vehicle):
        path = paths.REPO_ROOT / file
        if not path.exists():
            raise FileNotFoundError(f"data need '{name}' has no CSV at '{path}'")
        tables.append(pd.read_csv(path))
    columns = {frozenset(table.columns) for table in tables}
    if len(columns) > 1:
        raise ValueError(
            f"data need '{name}': its CSVs have different columns: "
            f"{[sorted(names) for names in columns]}"
        )
    table = pd.concat(tables, ignore_index=True)
    if "sex" in table.columns:
        table["sex"] = table["sex"].str.capitalize()
    if "wealth_quintile" in table.columns:
        table["wealth_quintile"] = table["wealth_quintile"].astype(int)
    for column in _AGE_COLUMNS:
        if column in table.columns:
            table[column] = table[column].astype(float)
    return table


def expand(table: pd.DataFrame, dimension: str, entries: Sequence[object]) -> pd.DataFrame:
    """Return a table that has a dimension, with a row for each of the entries.

    If the table does not have the dimension, each row is repeated for every entry. If the
    table has the dimension, the table is returned with the same rows. The table that is
    passed in is not changed.

    Parameters
    ----------
    table
        A table from `load`.
    dimension
        The dimension, such as `wealth_quintile` or `scenario`.
    entries
        The entries that the dimension must have, such as `[1, 2, 3, 4, 5]`.

    Raises
    ------
    ValueError
        If the table has the dimension, and its entries are not the ones in `entries`. The
        message has the dimension and the entries that differ.
    """
    if dimension not in table.columns:
        return table.merge(pd.DataFrame({dimension: list(entries)}), how="cross")
    found = set(table[dimension])
    expected = set(entries)
    if found != expected:
        raise ValueError(
            f"the table has different entries for '{dimension}'. It lacks "
            f"{sorted(expected - found, key=str)}, and it has the extra entries "
            f"{sorted(found - expected, key=str)}."
        )
    return table


def _is_required(name: str, location: str, vehicle: str) -> bool:
    """Whether the arm of a location and vehicle requires the data need."""
    return any(
        need_kind.name == name and need_kind.required(arm)
        for arm in arms.get_configured_arms()
        if (arm.location, arm.vehicle) == (location, vehicle)
        for need_kind in input_data_need.DATA_NEED_KINDS
    )
