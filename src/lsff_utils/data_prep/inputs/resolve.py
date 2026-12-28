"""Resolve a data need's parameters into long tables, with their units, for `call`.

A parameter's value is a number, a CSV in the data directory, or a lookup in an extract in
the extracts directory. A microdata source, such as `dhs`, reads the extract of its own
location, such as `nigeria/dhs.csv`. The `gates_foundation` source reads
`gates_foundation.csv`, which holds every location.
"""

from __future__ import annotations

import math
from collections import defaultdict
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

import pandas as pd

from lsff_utils.data_prep import layout
from lsff_utils.data_prep.compute import strategies
from lsff_utils.data_prep.compute.strategies import Parameter
from lsff_utils.data_prep.inputs import fields
from lsff_utils.data_prep.inputs.errors import ProblemCollector
from lsff_utils.data_prep.layout import Scope

if TYPE_CHECKING:
    from collections.abc import Collection, Hashable, Iterable, Mapping
    from pathlib import Path
    from typing import Any

    from lsff_utils.data_prep.inputs.input_data_need import InputDataNeed
    from lsff_utils.data_prep.inputs.source import ParameterReference

_QUINTILES = ("1", "2", "3", "4", "5")
_TOTAL = "total"
_PROVENANCE = ("source_sheet", "source_cell", "raw")
_AGE_COLUMNS = ("age_start", "age_end")
_UNDESCRIBED_COLUMNS = ("location", "vehicle", "metric")
_DESCRIBED_ROW_LIMIT = 5


class _ExtractedTables:
    """The extracts in a directory, each read and converted once when a lookup first
    needs it."""

    def __init__(self, extracts_dir: Path) -> None:
        """Start with no extract read."""
        self.extracts_dir = extracts_dir
        """The directory that holds the extracts."""
        self._tables: dict[str, pd.DataFrame] = {}
        """Each extract read so far, by its path in the directory, with every cell as text,
        in the forms of `_convert_extract`."""

    def get(self, relative_path: str) -> pd.DataFrame:
        """Return the extract at a path in the directory, such as `nigeria/dhs.csv`.

        Raise if the extract does not exist or cannot be read.
        """
        if relative_path not in self._tables:
            path = self.extracts_dir / relative_path
            if not path.is_file():
                raise ValueError(
                    f"extract '{relative_path}' does not exist in {self.extracts_dir}"
                )
            try:
                self._tables[relative_path] = _convert_extract(_read_csv(path))
            except ValueError as error:
                raise ValueError(f"extract '{relative_path}' {error}") from error
        return self._tables[relative_path]


def _convert_extract(extract: pd.DataFrame) -> pd.DataFrame:
    """Return an extract with `sex` in lowercase, as the data files write it."""
    if "sex" not in extract.columns:
        return extract
    return extract.assign(sex=extract["sex"].str.lower())


class _BroadcastError(ValueError):
    """Two parameters of one data need have different entries for a dimension."""

    def __init__(self, message: str, parameter: str) -> None:
        """Keep the parameter that disagreed, so the problem can point at its line."""
        super().__init__(message)
        self.parameter = parameter


def resolve_data_needs(
    needs: Collection[InputDataNeed], inputs_dir: Path, extracts_dir: Path
) -> None:
    """Resolve each data need of one inputs file, and set its parameters.

    A group owns the sources that its data needs share, and a data need that is not in a
    group owns its sources. Resolve the source values of each owner once, and then the
    data needs of the owner from them.

    Raise one InputError with every problem in the files, lookups and dimensions of the
    data needs. The parse stage has already checked the sources, the references, the
    units and the values that are written in the YAML.
    """
    extracts = _ExtractedTables(extracts_dir)
    with ProblemCollector() as problems:
        for owner_needs in _split_by_owner(needs):
            _resolve_owner(owner_needs, inputs_dir, extracts, problems)


def _split_by_owner(needs: Iterable[InputDataNeed]) -> list[list[InputDataNeed]]:
    """Return the data needs of one file in lists, where each list shares its sources.

    The owner of the sources is a group, or a data need that is not in a group. The data
    needs of a group are in one list, and each other data need is alone in its list.
    """
    needs_by_owner: defaultdict[str, list[InputDataNeed]] = defaultdict(list)
    for need in needs:
        # The owner's name is a top-level key of the file, so it names one owner
        owner_name = need.name if need.group is None else need.group.name
        needs_by_owner[owner_name].append(need)
    return list(needs_by_owner.values())


def _resolve_owner(
    needs: Collection[InputDataNeed],
    inputs_dir: Path,
    extracts: _ExtractedTables,
    problems: ProblemCollector,
) -> None:
    """Resolve the data needs of one owner, which share its sources.

    Resolve each source value that the data needs reference once, and then each data
    need from the tables. A source value that no parameter references is not resolved.
    """
    # One reference to each source value, with a data need that makes it. Two references
    # of one text point to one source value, so it does not matter which one is kept
    references = {
        str(reference): (need, reference)
        for need in needs
        for reference in need.parameter_references.values()
    }
    source_value_tables = {
        text: _resolve_source_value(need, reference, inputs_dir, extracts, problems)
        for text, (need, reference) in references.items()
    }
    for need in needs:
        _resolve_need(need, source_value_tables, problems)


def _resolve_source_value(
    need: InputDataNeed,
    reference: ParameterReference,
    inputs_dir: Path,
    extracts: _ExtractedTables,
    problems: ProblemCollector,
) -> pd.DataFrame | None:
    """Follow a reference of a data need to its source value, and return its table.

    If the source value has a problem, add it and return None.
    """
    source_value = need.get_source_value(reference)
    try:
        if source_value.filters is not None:
            extract = extracts.get(_get_extract_file(reference.source_name, need.path))
            return _resolve_lookup(extract, source_value.filters, need.path)
        if source_value.file is not None:
            return _resolve_file(inputs_dir, source_value.file)
        return _resolve_value(source_value.value)
    except ValueError as error:
        message = f"source '{reference.source_name}': {error}"
        problems.add(need.path, source_value.line, message)
        return None


def _get_extract_file(source_name: str, display_path: str) -> str:
    """Return the path of the extract that a lookup source reads, in the extracts directory.

    A microdata source reads the extract of the location of its inputs file, so `dhs` in
    `nigeria/wheat.yaml` gives `nigeria/dhs.csv`. `gates_foundation` gives
    `gates_foundation.csv` for every inputs file.
    """
    if source_name in fields.MICRODATA_SURVEY_FIELDS:
        location = _get_arm_filters(display_path)["location"]
        return layout.get_microdata_extract_file(source_name, location)
    return layout.GATES_FOUNDATION_EXTRACT_FILE


def _resolve_need(
    need: InputDataNeed,
    source_value_tables: Mapping[str, pd.DataFrame | None],
    problems: ProblemCollector,
) -> None:
    """Check and broadcast a data need's parameters, keeping their units.

    `source_value_tables` is the table of each source value of the data need's owner, by
    the text of its reference, such as `nfcms_2021.mean`. A table is None if the source
    value has a problem.

    Set the parameters on the data need if it has no problems. If a source value that it
    references has a problem, leave the data need unresolved. Add the problems of its own
    parameters to the collector.
    """
    parameters = {}
    # Check every parameter before stopping, so that every problem is reported
    for name, reference in need.parameter_references.items():
        parameters[name] = _resolve_parameter(need, reference, source_value_tables, problems)
    if None in parameters.values():
        return

    try:
        broadcast_tables = _broadcast(
            {name: parameter.table for name, parameter in parameters.items()}
        )
    except _BroadcastError as error:
        line = need.parameter_references[error.parameter].line
        problems.add(need.path, line, str(error))
        return
    need.parameters = {
        name: Parameter(broadcast_tables[name], parameter.unit)
        for name, parameter in parameters.items()
    }


def _resolve_parameter(
    need: InputDataNeed,
    reference: ParameterReference,
    source_value_tables: Mapping[str, pd.DataFrame | None],
    problems: ProblemCollector,
) -> Parameter | None:
    """Return the table and unit of the source value that a parameter references.

    Return None if the source value has a problem. Also return None if its table varies
    by scenario and the data need must not. That is a problem of the parameter, so it is
    added here, at the line of the parameter.
    """
    table = source_value_tables[str(reference)]
    if table is None:
        return None
    if "scenario" in _get_dimensions(table) and not need.kind.varies_by_scenario:
        problems.add(need.path, reference.line, f"'{need.name}' does not vary by scenario")
        return None
    return Parameter(table, need.get_source_value(reference).unit)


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


def _resolve_lookup(
    extract: pd.DataFrame, filters: Mapping[str, Any], display_path: str
) -> pd.DataFrame:
    """The rows of an extract that a lookup selects, as a table of dimensions and `value`.

    The data need's file gives the location and vehicle: `nigeria/wheat.yaml` selects the
    rows of Nigeria that are for wheat or for no vehicle. A `total` wealth quintile row is
    selected only when the filters ask for it. The rows must be one per combination of the
    dimensions that the filters leave open, and each must have a value. A dimension that
    is blank in every row is left out.

    Raises
    ------
    ValueError
        If the extract lacks a column the lookup needs, no row matches, a row has no
        value, a dimension is blank in some rows only, or the rows are not one per
        combination of their dimensions. The message lists the rows.
    """
    lookup_filters = {**_get_arm_filters(display_path), **filters}
    described = ", ".join(f"{column} {value}" for column, value in lookup_filters.items())
    rows = _select_rows(extract, lookup_filters, drop_totals="wealth_quintile" not in filters)
    _check_rows(rows, described)
    return _to_table(rows, filters, described)


def _select_rows(
    extract: pd.DataFrame, lookup_filters: Mapping[str, Any], drop_totals: bool
) -> pd.DataFrame:
    """Return the rows of an extract that match the lookup filters.

    Raise if the extract lacks a column that the lookup filters need.
    """
    needed = {*lookup_filters, "wealth_quintile", strategies.VALUE}
    missing = sorted(needed - set(extract.columns))
    if missing:
        raise ValueError(f"the extract has no columns {missing}")
    rows = extract
    for column, wanted in lookup_filters.items():
        if column == "vehicle":
            rows = rows[rows["vehicle"].isin([wanted, ""])]
        elif column in _AGE_COLUMNS:
            rows = rows[pd.to_numeric(rows[column], errors="coerce") == float(wanted)]
        else:
            rows = rows[rows[column] == str(wanted)]
    if drop_totals:
        rows = _drop_totals(rows)
    return rows


def _check_rows(rows: pd.DataFrame, described: str) -> None:
    """Raise if no row was selected or a selected row has no value."""
    if rows.empty:
        raise ValueError(f"no row of the extract has {described}")
    blank = rows[rows[strategies.VALUE].str.strip() == ""]
    if not blank.empty:
        raise ValueError(f"{described} has no value in {_describe_rows(blank)}")


def _to_table(rows: pd.DataFrame, filters: Mapping[str, Any], described: str) -> pd.DataFrame:
    """Return the selected rows as a table of the open dimension columns and `value`.

    Raise if a dimension is blank in some rows and not in others, or if the rows have
    more than one `pregnant` value. `pregnant` is not a dimension.
    """
    if "pregnant" in rows.columns and "pregnant" not in filters:
        pregnant_values = sorted(set(rows["pregnant"]))
        if len(pregnant_values) > 1:
            raise ValueError(
                f"{described} has more than one pregnant value {pregnant_values}; add a "
                "'pregnant' filter"
            )
    open_columns = [
        column
        for column in rows.columns
        if column in strategies.DIMENSIONS and column not in filters
    ]
    # A column that is blank in every row does not split this metric
    dimensions = [column for column in open_columns if (rows[column] != "").any()]
    for column in dimensions:
        if (rows[column] == "").any():
            raise ValueError(
                f"{described} has rows with and without {column}: {_describe_rows(rows)}"
            )
    table = rows[[*dimensions, strategies.VALUE]].reset_index(drop=True)
    try:
        table = _convert_values(table)
        _check_combinations(table)
    except ValueError as error:
        raise ValueError(f"{described} {error}: {_describe_rows(rows)}") from error
    return table


def _get_arm_filters(display_path: str) -> dict[str, str]:
    """The location and vehicle that a data need's file gives its lookups.

    An arm file such as `nigeria/wheat.yaml` gives both, a location file gives the
    location, and the global file gives neither.
    """
    path = PurePosixPath(display_path)
    scope = Scope.from_path(display_path)
    if scope == Scope.ARM:
        return {"location": path.parent.name, "vehicle": path.stem}
    if scope == Scope.LOCATION:
        return {"location": path.parent.name}
    return {}


def _describe_rows(rows: pd.DataFrame) -> str:
    """The rows of an extract, by where they came from if the extract records it.

    Otherwise each of the first rows is given by its columns that are not blank, leaving
    out the columns that every lookup selects by, such as `sex female, age_start
    15.0, age_end 125.0, wealth_quintile 3, value 118.2`.
    """
    if set(_PROVENANCE) <= set(rows.columns):
        return ", ".join(
            f"{row.source_sheet}!{row.source_cell} ({row.raw!r})" for row in rows.itertuples()
        )
    described = [
        _describe_row(row) for row in rows.head(_DESCRIBED_ROW_LIMIT).to_dict("records")
    ]
    if len(rows) > _DESCRIBED_ROW_LIMIT:
        described.append(f"and {len(rows) - _DESCRIBED_ROW_LIMIT} more")
    return "; ".join(described)


def _describe_row(row: Mapping[Hashable, Any]) -> str:
    """One row of an extract by its columns that are not blank, as `column value` pairs."""
    return ", ".join(
        f"{column} {value}"
        for column, value in row.items()
        if column not in _UNDESCRIBED_COLUMNS and value != ""
    )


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
    unknown = sorted(set(_get_dimensions(table)) - strategies.DIMENSIONS)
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
    """Return the table with its `value`, `age_start` and `age_end` columns as floats.

    Raise if the table has no rows, the table has only one of the age columns, a value is
    not a finite number or an age is not a number.
    """
    if table.empty:
        raise ValueError("has no rows")
    age_columns = [column for column in _AGE_COLUMNS if column in table.columns]
    if len(age_columns) == 1:
        raise ValueError(f"has {age_columns[0]} without the other age column")
    values = pd.to_numeric(table[strategies.VALUE].str.strip(), errors="coerce")
    if values.isna().any() or not values.map(math.isfinite).all():
        raise ValueError("has non-numeric values")
    table = table.assign(**{strategies.VALUE: values.astype(float)})
    for column in age_columns:
        ages = pd.to_numeric(table[column].str.strip(), errors="coerce")
        not_numbers = sorted(set(table.loc[ages.isna(), column]))
        if not_numbers:
            raise ValueError(f"has {column} values that are not numbers {not_numbers}")
        table = table.assign(**{column: ages.astype(float)})
    return table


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
    expected_rows = math.prod(
        len(_get_entries(table, group)) for group in _get_dimension_groups(table)
    )
    if len(table) != expected_rows:
        raise ValueError("is missing combinations")


def _broadcast(tables: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Give every table the union of the dimensions, repeating values over missing ones.

    `age_start` and `age_end` are one dimension: each entry is a pair of them.
    """
    entries: dict[tuple[str, ...], list[Any]] = {}
    owner: dict[tuple[str, ...], str] = {}
    for name, table in tables.items():
        for group in _get_dimension_groups(table):
            these = _get_entries(table, group)
            if group not in entries:
                entries[group] = these
                owner[group] = name
            elif set(these) != set(entries[group]):
                raise _BroadcastError(
                    f"'{name}' has {', '.join(group)} entries {sorted(map(str, these))} "
                    f"but '{owner[group]}' has {sorted(map(str, entries[group]))}",
                    name,
                )

    broadcast_tables = {}
    for name, table in tables.items():
        own = _get_dimensions(table)
        result = table.copy()
        missing: list[str] = []
        for group, group_entries in entries.items():
            if group[0] in own:
                continue
            result = result.merge(
                pd.DataFrame(group_entries, columns=list(group)), how="cross"
            )
            missing.extend(group)
        broadcast_tables[name] = result[[*own, *missing, strategies.VALUE]].reset_index(
            drop=True
        )
    return broadcast_tables


def _get_dimension_groups(table: pd.DataFrame) -> list[tuple[str, ...]]:
    """The table's dimensions, with `age_start` and `age_end` together as one."""
    dimensions = _get_dimensions(table)
    groups: list[tuple[str, ...]] = [
        (column,) for column in dimensions if column not in _AGE_COLUMNS
    ]
    if "age_start" in dimensions:
        groups.append(_AGE_COLUMNS)
    return groups


def _get_entries(table: pd.DataFrame, group: tuple[str, ...]) -> list[Any]:
    """The distinct entries of a dimension: values, or pairs for the age columns."""
    rows = table[list(group)].drop_duplicates().itertuples(index=False, name=None)
    return [row[0] if len(group) == 1 else row for row in rows]
