"""Resolve a data need's parameters into long tables the strategy registry accepts."""

import dataclasses
import math
import pathlib
from collections.abc import Mapping
from typing import Any, Sequence

import pandas as pd

from lsff_utils.data_prep.inputs.errors import Problem
from lsff_utils.data_prep.inputs.model import DataNeed, Source, check_source, is_number
from lsff_utils.data_prep.inputs.spec import DATA_DIR, DIMENSIONS, Arm, arm_file
from lsff_utils.data_prep.strategies import (
    UNITS,
    VALUE,
    ComputeStrategyError,
    StrategyRegistry,
)

QUINTILES = ("1", "2", "3", "4", "5", "total")
SEXES = ("female", "male")
CONVERSIONS = {("%", "proportion"): 0.01, ("ppm", "mcg/g"): 1.0, ("g/dL", "g/L"): 10.0}
KNOWN_UNITS = UNITS | {given for given, _ in CONVERSIONS}
NON_NEGATIVE_UNITS = ("g/day", "mcg/g")


@dataclasses.dataclass(frozen=True)
class ResolvedNeed:
    """A data need whose parameters are checked and ready for its compute strategy."""

    name: str
    """The data need's name, such as `consumption`."""
    compute_strategy: str
    """The name of the compute strategy to call."""
    parameters: dict[str, pd.DataFrame]
    """Each parameter as a long table of dimension columns and `value`, broadcast."""
    path: str
    """The file the data need is in, relative to the inputs directory."""
    line: int
    """The 1-based line of the data need's key."""


class BroadcastError(ValueError):
    """Two parameters of one data need have different entries for a dimension."""

    def __init__(self, message: str, parameter: str) -> None:
        """Keep the parameter that disagreed, so the problem can point at its line."""
        super().__init__(message)
        self.parameter = parameter


def _dimension_sets(scenarios: Sequence[str]) -> list[tuple[str, tuple[str, ...]]]:
    """Each dimension a value mapping may use, with its full set of labels."""
    return [
        ("wealth_quintile", QUINTILES),
        ("sex", SEXES),
        ("scenario", tuple(str(scenario) for scenario in scenarios)),
    ]


def is_named_set(value: Any, scenarios: Sequence[str]) -> bool:
    """Whether a `value` mapping is a named set: none of its keys are dimension labels."""
    if not isinstance(value, Mapping) or not value:
        return False
    labels = {
        label
        for _, dimension_labels in _dimension_sets(scenarios)
        for label in dimension_labels
    }
    return not any(str(key) in labels for key in value)


def _as_number(value: Any) -> float:
    """A value as a finite float. Raise ValueError if it is not one."""
    if not is_number(value):
        raise ValueError(f"value {value!r} is not a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"value {value!r} is not a finite number")
    return number


def resolve_value(value: Any, scenarios: Sequence[str]) -> pd.DataFrame:
    """A number or a one-dimension mapping as a table of dimension columns and `value`."""
    if is_number(value):
        return pd.DataFrame({VALUE: [_as_number(value)]})
    if not isinstance(value, Mapping):
        raise ValueError(
            f"value must be a number or a mapping of one dimension's labels to numbers, "
            f"got {value!r}"
        )
    by_label = {str(key): entry for key, entry in value.items()}
    for dimension, labels in _dimension_sets(scenarios):
        if labels and set(by_label) == set(labels):
            return pd.DataFrame(
                {
                    dimension: list(labels),
                    VALUE: [_as_number(by_label[label]) for label in labels],
                }
            )
    raise ValueError(
        f"keys {sorted(by_label)} are not one dimension's full set: wealth quintiles "
        f"{list(QUINTILES)}, sexes {list(SEXES)} or scenarios {list(scenarios)}"
    )


def resolve_file(inputs_dir: pathlib.Path, relative_path: str) -> pd.DataFrame:
    """A long CSV under `data/` as a table of dimension columns and `value`."""
    where = f"file '{relative_path}'"
    parts = pathlib.PurePosixPath(str(relative_path).replace("\\", "/")).parts
    if len(parts) < 2 or parts[0] != DATA_DIR or ".." in parts:
        raise ValueError(f"{where}: file must be under {DATA_DIR}/")
    path = pathlib.Path(inputs_dir, *parts)
    if not path.is_file():
        raise ValueError(f"{where} does not exist")
    try:
        table = pd.read_csv(path, dtype=str, keep_default_na=False)
    except Exception as error:
        raise ValueError(f"{where} could not be read as CSV: {error}") from error
    if VALUE not in table.columns:
        raise ValueError(f"{where} has no '{VALUE}' column")
    dimensions = [str(column) for column in table.columns if column != VALUE]
    unknown = sorted(set(dimensions) - DIMENSIONS)
    if unknown:
        raise ValueError(f"{where} has unknown dimension columns {unknown}")
    if table.empty:
        raise ValueError(f"{where} has no rows")
    values = pd.to_numeric(table[VALUE].str.strip(), errors="coerce")
    if values.isna().any() or not values.map(math.isfinite).all():
        raise ValueError(f"{where} has non-numeric values")
    table = table[dimensions].copy()
    table[VALUE] = values.astype(float)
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


def convert_units(table: pd.DataFrame, given: str | None, expected: str) -> pd.DataFrame:
    """The table in the expected unit. Does not range-check."""
    converted = table.copy()
    if given is None or given == expected:
        return converted
    if (given, expected) in CONVERSIONS:
        converted[VALUE] = converted[VALUE] * CONVERSIONS[(given, expected)]
        return converted
    if given not in KNOWN_UNITS:
        raise ValueError(f"unknown unit '{given}'")
    raise ValueError(f"cannot convert {given} to {expected}")


def check_range(table: pd.DataFrame, unit: str) -> None:
    """Raise if values fall outside the unit's range."""
    values = table[VALUE]
    if unit == "proportion":
        bad = values[(values < 0) | (values > 1)]
        allowed = "0 to 1"
    elif unit in NON_NEGATIVE_UNITS:
        bad = values[values < 0]
        allowed = "0 or more"
    else:
        return
    if not bad.empty:
        raise ValueError(
            f"values {sorted(float(value) for value in bad)} are out of range for {unit} "
            f"({allowed})"
        )


def _dimensions_of(table: pd.DataFrame) -> list[str]:
    """The table's dimension columns, which are all columns but `value`."""
    return [column for column in table.columns if column != VALUE]


def broadcast(tables: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Give every table the union of the dimensions, repeating values over missing ones."""
    entries: dict[str, list[str]] = {}
    owner: dict[str, str] = {}
    for name, table in tables.items():
        for dimension in _dimensions_of(table):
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
        own = _dimensions_of(table)
        missing = [dimension for dimension in entries if dimension not in own]
        result = table.copy()
        for dimension in missing:
            result = result.merge(pd.DataFrame({dimension: entries[dimension]}), how="cross")
        broadcast_tables[name] = result[[*own, *missing, VALUE]].reset_index(drop=True)
    return broadcast_tables


@dataclasses.dataclass
class _NeedResolver:
    """Resolves one data need's parameters and collects its problems."""

    need: DataNeed
    """The data need being resolved."""
    inputs_dir: pathlib.Path
    """The inputs directory, which file sources are relative to."""
    scenarios: tuple[str, ...]
    """The scenarios a scenario mapping in the data need's file must cover."""
    problems: list[Problem] = dataclasses.field(default_factory=list)
    """The problems found so far."""
    source_ok: dict[str, bool] = dataclasses.field(default_factory=dict)
    """Whether each source checked so far has no problems, so each is checked once."""

    def problem(self, line: int, message: str) -> None:
        """Record a problem at a line of the data need's file."""
        self.problems.append(Problem(self.need.path, line, message))

    def check_source(self, source: Source) -> bool:
        """Check a source the first time it is used, and return whether it is valid."""
        if source.name not in self.source_ok:
            source_problems = check_source(source, self.need.path)
            if not source_problems:
                source_problems = self._unit_problems(source)
            self.problems.extend(source_problems)
            self.source_ok[source.name] = not source_problems
        return self.source_ok[source.name]

    def _unit_problems(self, source: Source) -> list[Problem]:
        """Unknown units, and units given for value names the source does not have."""
        units = source.fields.get("units")
        if units is None:
            return []
        named = self._named_values(source)
        given_units = [units] if isinstance(units, str) else list(units.values())
        problems = [
            Problem(self.need.path, source.line, f"unknown unit '{unit}'")
            for unit in given_units
            if unit not in KNOWN_UNITS
        ]
        if isinstance(units, Mapping):
            problems.extend(
                Problem(
                    self.need.path,
                    source.line,
                    f"units names '{value_name}', which source '{source.name}' does not "
                    "have",
                )
                for value_name in map(str, units)
                if value_name not in named
            )
        return problems

    def _named_values(self, source: Source) -> list[str]:
        """The value names of a named set source, or an empty list for any other source."""
        value: Any = source.fields.get("value")
        if is_named_set(value, self.scenarios):
            return [str(key) for key in value]
        return []

    def resolve_parameter(
        self, parameter: str, reference: str, strategy_name: str, expected_unit: str | None
    ) -> pd.DataFrame | None:
        """Follow a parameter to its source and return its table, or None on a problem."""
        line = self.need.parameter_line(parameter)
        source_name, dot, value_name = reference.partition(".")
        source = self.need.sources.get(source_name)
        if source is None:
            self.problem(
                line,
                f"parameter '{parameter}' names source '{source_name}' that does not exist",
            )
            return None
        if not self.check_source(source):
            return None

        named_values = self._named_values(source)
        raw_value: Any = source.fields.get("value")
        if named_values:
            if not dot:
                example = parameter if parameter in named_values else named_values[0]
                self.problem(
                    line,
                    f"parameter '{parameter}' names the named set '{source_name}'; name one "
                    f"of its values, such as '{source_name}.{example}'",
                )
                return None
            if value_name not in named_values:
                self.problem(line, f"source '{source_name}' has no value '{value_name}'")
                return None
            raw_value = {str(key): entry for key, entry in raw_value.items()}[value_name]
        elif dot:
            self.problem(line, f"source '{source_name}' has no named values")
            return None

        try:
            if "file" in source.fields:
                table = resolve_file(self.inputs_dir, source.fields["file"])
            else:
                table = resolve_value(raw_value, self.scenarios)
        except ValueError as error:
            self.problem(source.line, f"source '{source_name}': {error}")
            return None

        if expected_unit is not None:
            units = source.fields.get("units")
            given = units if isinstance(units, str) else None
            if isinstance(units, Mapping) and dot:
                given = {str(key): unit for key, unit in units.items()}.get(value_name)
            if given is not None and given != expected_unit:
                if (given, expected_unit) not in CONVERSIONS:
                    what = value_name if dot else source_name
                    expecter = (
                        f"compute strategy '{strategy_name}'"
                        if strategy_name != "identity"
                        else f"data need '{self.need.name}'"
                    )
                    self.problem(
                        source.line,
                        f"source '{source_name}' gives '{what}' in {given}, but {expecter} "
                        f"expects {expected_unit} for parameter '{parameter}'",
                    )
                    return None
            try:
                table = convert_units(table, given, expected_unit)
                check_range(table, expected_unit)
            except ValueError as error:
                self.problem(source.line, f"source '{source_name}': {error}")
                return None

        disallowed = [
            dimension
            for dimension in _dimensions_of(table)
            if dimension not in self.need.spec.dimensions
        ]
        for dimension in disallowed:
            self.problem(line, f"'{self.need.name}' does not vary by {dimension}")
        if disallowed:
            return None
        return table


def resolve_need(
    need: DataNeed,
    registry: StrategyRegistry,
    inputs_dir: pathlib.Path,
    scenarios: tuple[str, ...],
) -> tuple[ResolvedNeed | None, list[Problem]]:
    """Resolve, convert, check and broadcast a data need's parameters."""
    resolver = _NeedResolver(need, inputs_dir, scenarios)
    strategy_name = need.compute_strategy
    strategy_line = need.field_line("compute_strategy")
    parameters_line = need.field_line("parameters")
    try:
        strategy = registry.get(strategy_name)
    except ComputeStrategyError:
        resolver.problem(strategy_line, f"unknown compute strategy '{strategy_name}'")
        return None, resolver.problems

    if strategy.any_parameters:
        expected_units = dict(need.spec.values)
        if set(need.parameters) != set(expected_units):
            resolver.problem(
                parameters_line,
                f"identity parameters must be the value names of '{need.name}': "
                f"{sorted(expected_units)}, got {sorted(need.parameters)}",
            )
    else:
        expected_units = dict(strategy.units)
        if set(need.parameters) != set(strategy.parameters):
            resolver.problem(
                parameters_line,
                f"compute strategy '{strategy_name}' takes parameters "
                f"{sorted(strategy.parameters)}, got {sorted(need.parameters)}",
            )

    tables = {}
    for parameter, reference in need.parameters.items():
        table = resolver.resolve_parameter(
            parameter, reference, strategy_name, expected_units.get(parameter)
        )
        if table is not None:
            tables[parameter] = table
    if resolver.problems:
        return None, resolver.problems
    if not tables:
        resolver.problem(parameters_line, f"data need '{need.name}' has no parameters")
        return None, resolver.problems

    try:
        tables = broadcast(tables)
    except BroadcastError as error:
        resolver.problem(need.parameter_line(error.parameter), str(error))
        return None, resolver.problems
    return (
        ResolvedNeed(need.name, strategy_name, tables, need.path, need.line),
        resolver.problems,
    )


def resolve_needs(
    parsed: dict[str, dict[str, DataNeed]],
    registry: StrategyRegistry,
    inputs_dir: pathlib.Path,
    arms: Sequence[Arm],
) -> tuple[dict[str, dict[str, ResolvedNeed]], list[Problem]]:
    """Resolve each data need once, in its own file, by file and then name."""
    scenarios_by_file = {arm_file(arm.location, arm.vehicle): arm.scenarios for arm in arms}
    resolved: dict[str, dict[str, ResolvedNeed]] = {}
    problems = []
    for display_path, needs in parsed.items():
        scenarios = scenarios_by_file.get(display_path, ())
        resolved[display_path] = {}
        for name, need in needs.items():
            resolved_need, need_problems = resolve_need(need, registry, inputs_dir, scenarios)
            problems.extend(need_problems)
            if resolved_need is not None:
                resolved[display_path][name] = resolved_need
    return resolved, problems
