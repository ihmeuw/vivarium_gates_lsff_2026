"""Resolve a data need's parameters into long tables, with their units, for `call`."""

import math
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import Any, Sequence

import pandas as pd

from lsff_utils.data_prep import strategies
from lsff_utils.data_prep.inputs import layout, parser, reader
from lsff_utils.data_prep.inputs.arms import Arm
from lsff_utils.data_prep.inputs.data_need import DataNeed
from lsff_utils.data_prep.inputs.errors import ProblemCollector
from lsff_utils.data_prep.strategies import Parameter, Strategy, StrategyRegistry

DIMENSIONS = frozenset({"wealth_quintile", "sex", "scenario", "age_group"})
QUINTILES = ("1", "2", "3", "4", "5", "total")
SEXES = ("female", "male")


class BroadcastError(ValueError):
    """Two parameters of one data need have different entries for a dimension."""

    def __init__(self, message: str, parameter: str) -> None:
        """Keep the parameter that disagreed, so the problem can point at its line."""
        super().__init__(message)
        self.parameter = parameter


def _get_dimension_sets(scenarios: Sequence[str]) -> list[tuple[str, tuple[str, ...]]]:
    """Each dimension a value mapping may use, with its full set of labels."""
    return [
        ("wealth_quintile", QUINTILES),
        ("sex", SEXES),
        ("scenario", tuple(str(scenario) for scenario in scenarios)),
    ]


def _to_number(value: Any) -> float:
    """A value as a finite float. Raise ValueError if it is not one."""
    if not parser.is_number(value):
        raise ValueError(f"value {value!r} is not a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"value {value!r} is not a finite number")
    return number


def resolve_value(value: Any, scenarios: Sequence[str]) -> pd.DataFrame:
    """A number or a one-dimension mapping as a table of dimension columns and `value`."""
    if parser.is_number(value):
        return pd.DataFrame({strategies.VALUE: [_to_number(value)]})
    if not isinstance(value, Mapping):
        raise ValueError(
            f"value must be a number or a mapping of one dimension's labels to numbers, "
            f"got {value!r}"
        )
    by_label = {str(key): entry for key, entry in value.items()}
    for dimension, labels in _get_dimension_sets(scenarios):
        if labels and set(by_label) == set(labels):
            return pd.DataFrame(
                {
                    dimension: list(labels),
                    strategies.VALUE: [_to_number(by_label[label]) for label in labels],
                }
            )
    raise ValueError(
        f"keys {sorted(by_label)} are not one dimension's full set: wealth quintiles "
        f"{list(QUINTILES)}, sexes {list(SEXES)} or scenarios {list(scenarios)}"
    )


def resolve_file(inputs_dir: Path, relative_path: str) -> pd.DataFrame:
    """A long CSV under `data/` as a table of dimension columns and `value`."""
    where = f"file '{relative_path}'"
    parts = PurePosixPath(str(relative_path).replace("\\", "/")).parts
    if len(parts) < 2 or parts[0] != layout.DATA_DIR or ".." in parts:
        raise ValueError(f"{where}: file must be under {layout.DATA_DIR}/")
    path = Path(inputs_dir, *parts)
    if not path.is_file():
        raise ValueError(f"{where} does not exist")
    try:
        table = pd.read_csv(path, dtype=str, keep_default_na=False)
    except Exception as error:
        raise ValueError(f"{where} could not be read as CSV: {error}") from error
    if strategies.VALUE not in table.columns:
        raise ValueError(f"{where} has no '{strategies.VALUE}' column")
    dimensions = [str(column) for column in table.columns if column != strategies.VALUE]
    unknown = sorted(set(dimensions) - DIMENSIONS)
    if unknown:
        raise ValueError(f"{where} has unknown dimension columns {unknown}")
    if table.empty:
        raise ValueError(f"{where} has no rows")
    values = pd.to_numeric(table[strategies.VALUE].str.strip(), errors="coerce")
    if values.isna().any() or not values.map(math.isfinite).all():
        raise ValueError(f"{where} has non-numeric values")
    table = table[dimensions].copy()
    table[strategies.VALUE] = values.astype(float)
    if "wealth_quintile" in dimensions:
        missing_quintiles = sorted(set(QUINTILES) - set(table["wealth_quintile"]))
        if missing_quintiles:
            raise ValueError(f"{where} is missing wealth quintiles {missing_quintiles}")
    if dimensions:
        if table.duplicated(subset=dimensions).any():
            raise ValueError(f"{where} repeats combinations")
        expected_rows = math.prod(table[dimension].nunique() for dimension in dimensions)
        if len(table) != expected_rows:
            raise ValueError(f"{where} is missing combinations")
    elif len(table) != 1:
        raise ValueError(f"{where} has no dimension columns but {len(table)} rows")
    return table.reset_index(drop=True)


def _get_dimensions(table: pd.DataFrame) -> list[str]:
    """The table's dimension columns, which are all columns but `value`."""
    return [column for column in table.columns if column != strategies.VALUE]


def broadcast(tables: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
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
                raise BroadcastError(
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


def _find_fields(need: DataNeed, reference: str) -> tuple[Mapping[Any, Any], int]:
    """Return the fields that a parameter's reference points to, and their line.

    A reference such as `nfcms_2021` points to the fields of that source. A reference
    such as `nfcms_2021.mean` points to the fields of one named value of the source. The
    parse stage has checked that the reference fits the source.
    """
    source_name, dot, value_name = reference.partition(".")
    source = need.sources[source_name]
    if not dot:
        return source.fields, source.line
    named_values = source.fields["values"]
    key = next(key for key in named_values if str(key) == value_name)
    return named_values[key], reader.get_key_line(named_values, key, source.line)


def _check_unit(
    need: DataNeed,
    parameter: str,
    reference: str,
    unit: str,
    strategy: Strategy,
    line: int,
    problems: ProblemCollector,
) -> bool:
    """Return whether a parameter's unit is known and fits what the strategy expects.

    The unit fits if it can be converted to the unit that the strategy expects. For the
    identity strategy, which does not convert, it must be the unit of the data need kind.
    If the unit does not fit, add a problem.
    """
    source_name, dot, value_name = reference.partition(".")
    what = value_name if dot else source_name
    if unit not in strategies.KNOWN_UNITS:
        problems.add(need.path, line, f"source '{source_name}': unknown unit '{unit}'")
        return False
    if strategy.name == strategies.IDENTITY:
        target = need.kind.units.get(parameter)
        if target is not None and unit != target:
            message = (
                f"source '{source_name}' gives '{what}' in {unit}, but data need "
                f"'{need.name}' uses identity, which does not convert units, so it "
                f"must be given in {target}"
            )
            problems.add(need.path, line, message)
            return False
    else:
        target = strategy.units.get(parameter)
        if target is not None and not strategies.can_convert(unit, target):
            message = (
                f"source '{source_name}' gives '{what}' in {unit}, but compute strategy "
                f"'{strategy.name}' expects {target} for parameter '{parameter}'"
            )
            problems.add(need.path, line, message)
            return False
    return True


def _resolve_parameter(
    need: DataNeed,
    parameter: str,
    reference: str,
    strategy: Strategy,
    inputs_dir: Path,
    scenarios: tuple[str, ...],
    problems: ProblemCollector,
) -> Parameter | None:
    """Follow a parameter to its source, and return its table and unit.

    If the parameter has a problem, add it and return None.
    """
    fields, fields_line = _find_fields(need, reference)
    try:
        if "file" in fields:
            table = resolve_file(inputs_dir, fields["file"])
        else:
            table = resolve_value(fields["value"], scenarios)
    except ValueError as error:
        source_name = reference.partition(".")[0]
        problems.add(need.path, fields_line, f"source '{source_name}': {error}")
        return None

    unit = str(fields["units"])
    if not _check_unit(need, parameter, reference, unit, strategy, fields_line, problems):
        return None
    if "scenario" in _get_dimensions(table) and not need.kind.varies_by_scenario:
        line = need.get_parameter_line(parameter)
        problems.add(need.path, line, f"'{need.name}' does not vary by scenario")
        return None
    return Parameter(table, unit)


def resolve_need(
    need: DataNeed,
    registry: StrategyRegistry,
    inputs_dir: Path,
    scenarios: tuple[str, ...],
    problems: ProblemCollector,
) -> None:
    """Resolve, check and broadcast a data need's parameters, keeping their units.

    Set the parameters on the data need if it has no problems. Add its problems to the
    collector if it has some.
    """
    count = problems.count
    parameters_line = need.get_field_line("parameters")
    strategy = registry.get_strategy(need.compute_strategy)

    if strategy.name == strategies.IDENTITY:
        value_names = sorted(need.kind.value_names)
        if sorted(need.parameter_references) != value_names:
            message = (
                f"identity parameters must be the value names of '{need.name}': "
                f"{value_names}, got {sorted(need.parameter_references)}"
            )
            problems.add(need.path, parameters_line, message)
    elif set(need.parameter_references) != set(strategy.parameter_names):
        message = (
            f"compute strategy '{strategy.name}' takes parameters "
            f"{sorted(strategy.parameter_names)}, got {sorted(need.parameter_references)}"
        )
        problems.add(need.path, parameters_line, message)

    parameters = {}
    for name, reference in need.parameter_references.items():
        parameter = _resolve_parameter(
            need, name, reference, strategy, inputs_dir, scenarios, problems
        )
        if parameter is not None:
            parameters[name] = parameter
    if problems.count != count:
        return

    try:
        tables = broadcast({name: parameter.table for name, parameter in parameters.items()})
    except BroadcastError as error:
        problems.add(need.path, need.get_parameter_line(error.parameter), str(error))
        return
    need.parameters = {
        name: Parameter(tables[name], parameter.unit)
        for name, parameter in parameters.items()
    }


def resolve_data_needs(
    needs_by_path: dict[str, dict[str, DataNeed]],
    registry: StrategyRegistry,
    inputs_dir: Path,
    arms: Sequence[Arm],
) -> None:
    """Resolve each data need once, in its own file, and set its parameters.

    Raise one InputError with every problem in the values, files, units and dimensions of
    the data needs. The parse stage has already checked the sources and the references.
    """
    scenarios_by_file = {arm.file: arm.scenarios for arm in arms}
    with ProblemCollector() as problems:
        for display_path, needs in needs_by_path.items():
            scenarios = scenarios_by_file.get(display_path, ())
            for need in needs.values():
                resolve_need(need, registry, inputs_dir, scenarios, problems)
