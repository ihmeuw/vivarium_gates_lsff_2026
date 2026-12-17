"""Resolve a data need's parameters into long tables, with their units, for `call`."""

from __future__ import annotations

import math
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

import pandas as pd

from lsff_utils.data_prep import strategies
from lsff_utils.data_prep.inputs import layout
from lsff_utils.data_prep.inputs.errors import ProblemCollector
from lsff_utils.data_prep.strategies import Parameter

if TYPE_CHECKING:
    from pathlib import Path

    from lsff_utils.data_prep.inputs.data_need import DataNeed, ParameterReference

_DIMENSIONS = frozenset({"wealth_quintile", "sex", "scenario", "age_group"})
_QUINTILES = ("1", "2", "3", "4", "5")
_TOTAL = "total"


class _BroadcastError(ValueError):
    """Two parameters of one data need have different entries for a dimension."""

    def __init__(self, message: str, parameter: str) -> None:
        """Keep the parameter that disagreed, so the problem can point at its line."""
        super().__init__(message)
        self.parameter = parameter


def resolve_data_needs(
    needs_by_path: dict[str, dict[str, DataNeed]], inputs_dir: Path
) -> None:
    """Resolve each data need once, in its own file, and set its parameters.

    Raise one InputError with every problem in the files and dimensions of the data
    needs. The parse stage has already checked the sources, the references, the units
    and the values that are written in the YAML.
    """
    with ProblemCollector() as problems:
        for needs in needs_by_path.values():
            for need in needs.values():
                _resolve_need(need, inputs_dir, problems)


def _resolve_need(
    need: DataNeed,
    inputs_dir: Path,
    problems: ProblemCollector,
) -> None:
    """Resolve, check and broadcast a data need's parameters, keeping their units.

    Set the parameters on the data need if it has no problems. Add its problems to the
    collector if it has some.
    """
    count = problems.count
    parameters = {}
    for name, reference in need.parameter_references.items():
        parameter = _resolve_parameter(need, reference, inputs_dir, problems)
        if parameter is not None:
            parameters[name] = parameter
    if problems.count != count:
        return

    try:
        tables = _broadcast({name: parameter.table for name, parameter in parameters.items()})
    except _BroadcastError as error:
        line = need.parameter_references[error.parameter].line
        problems.add(need.path, line, str(error))
        return
    need.parameters = {
        name: Parameter(tables[name], parameter.unit)
        for name, parameter in parameters.items()
    }


def _resolve_parameter(
    need: DataNeed,
    reference: ParameterReference,
    inputs_dir: Path,
    problems: ProblemCollector,
) -> Parameter | None:
    """Follow a parameter's reference to its source, and return its table and unit.

    If the parameter has a problem, add it and return None.
    """
    source_value = need.get_source_value(reference)
    if source_value.file is None:
        table = _resolve_value(source_value.value)
    else:
        try:
            table = _resolve_file(inputs_dir, source_value.file)
        except ValueError as error:
            message = f"source '{reference.source_name}': {error}"
            problems.add(need.path, source_value.line, message)
            return None

    if "scenario" in _get_dimensions(table) and not need.kind.varies_by_scenario:
        problems.add(need.path, reference.line, f"'{need.name}' does not vary by scenario")
        return None
    return Parameter(table, source_value.unit)


def _resolve_value(value: float) -> pd.DataFrame:
    """A number as a table with one row and the column `value`."""
    return pd.DataFrame({strategies.VALUE: [float(value)]})


def _resolve_file(inputs_dir: Path, relative_path: str) -> pd.DataFrame:
    """A long CSV in the data directory as a table of dimension columns and `value`.

    `relative_path` is relative to the data directory, as `file` gives it in the YAML.
    Rows whose wealth quintile is `total` are dropped without being checked.

    Raises
    ------
    ValueError
        If the file is not in the data directory, cannot be read, or does not hold one
        value for every combination of its dimensions. The message starts with the path.
    """
    try:
        path = _find_data_file(inputs_dir, relative_path)
        table = _read_csv(path)
        _check_columns(table)
        table = _drop_totals(table)
        table = _convert_values(table)
        _check_combinations(table)
    except ValueError as error:
        raise ValueError(f"file '{relative_path}' {error}") from error
    return table


def _find_data_file(inputs_dir: Path, relative_path: str) -> Path:
    """Return the path of a file in the data directory.

    `relative_path` is relative to the data directory. Raise if it is absolute, if it has
    a `..` part, or if the file does not exist.
    """
    file = PurePosixPath(relative_path)
    if file.is_absolute() or ".." in file.parts:
        raise ValueError(f"must be a path inside {layout.DATA_DIR}/")
    path = inputs_dir / layout.DATA_DIR / file
    if not path.is_file():
        raise ValueError(f"does not exist in {layout.DATA_DIR}/")
    return path


def _read_csv(path: Path) -> pd.DataFrame:
    """Return a CSV file as a table with every cell as text. Raise if it cannot be read."""
    try:
        return pd.read_csv(path, dtype=str, keep_default_na=False)
    except Exception as error:
        raise ValueError(f"could not be read as CSV: {error}") from error


def _check_columns(table: pd.DataFrame) -> None:
    """Raise if the table has no `value` column or has a column that is not a dimension."""
    if strategies.VALUE not in table.columns:
        raise ValueError(f"has no '{strategies.VALUE}' column")
    unknown = sorted(set(_get_dimensions(table)) - _DIMENSIONS)
    if unknown:
        raise ValueError(f"has unknown dimension columns {unknown}")


def _drop_totals(table: pd.DataFrame) -> pd.DataFrame:
    """Return the table without the rows whose wealth quintile is `total`."""
    if "wealth_quintile" not in table.columns:
        return table
    return table[table["wealth_quintile"] != _TOTAL].reset_index(drop=True)


def _get_dimensions(table: pd.DataFrame) -> list[str]:
    """The table's dimension columns, which are all columns but `value`."""
    return [column for column in table.columns if column != strategies.VALUE]


def _convert_values(table: pd.DataFrame) -> pd.DataFrame:
    """Return the table with its `value` column as floats.

    Raise if the table has no rows or a value is not a finite number.
    """
    if table.empty:
        raise ValueError("has no rows")
    values = pd.to_numeric(table[strategies.VALUE].str.strip(), errors="coerce")
    if values.isna().any() or not values.map(math.isfinite).all():
        raise ValueError("has non-numeric values")
    return table.assign(**{strategies.VALUE: values.astype(float)})


def _check_combinations(table: pd.DataFrame) -> None:
    """Raise if the table's rows are not every combination of its dimensions, once each.

    A `wealth_quintile` column must hold every wealth quintile from 1 to 5. A table with no
    dimension columns must have one row.
    """
    dimensions = _get_dimensions(table)
    if "wealth_quintile" in dimensions:
        missing_quintiles = sorted(set(_QUINTILES) - set(table["wealth_quintile"]))
        if missing_quintiles:
            raise ValueError(f"is missing wealth quintiles {missing_quintiles}")
    if not dimensions:
        if len(table) != 1:
            raise ValueError(f"has no dimension columns but {len(table)} rows")
        return
    if table.duplicated(subset=dimensions).any():
        raise ValueError("repeats combinations")
    expected_rows = math.prod(table[dimension].nunique() for dimension in dimensions)
    if len(table) != expected_rows:
        raise ValueError("is missing combinations")


def _broadcast(tables: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Give every table the union of the dimensions, repeating values over missing ones."""
    entries: dict[str, list[str]] = {}
    owner: dict[str, str] = {}
    for name, table in tables.items():
        for dimension in _get_dimensions(table):
            these = list(pd.unique(table[dimension]))
            if dimension not in entries:
                entries[dimension] = these
                owner[dimension] = name
            elif set(these) != set(entries[dimension]):
                raise _BroadcastError(
                    f"'{name}' has {dimension} entries {sorted(map(str, these))} but "
                    f"'{owner[dimension]}' has {sorted(map(str, entries[dimension]))}",
                    name,
                )

    broadcast_tables = {}
    for name, table in tables.items():
        own = _get_dimensions(table)
        missing = [dimension for dimension in entries if dimension not in own]
        result = table.copy()
        for dimension in missing:
            result = result.merge(pd.DataFrame({dimension: entries[dimension]}), how="cross")
        broadcast_tables[name] = result[[*own, *missing, strategies.VALUE]].reset_index(
            drop=True
        )
    return broadcast_tables
