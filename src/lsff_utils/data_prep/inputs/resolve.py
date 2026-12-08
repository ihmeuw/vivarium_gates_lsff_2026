"""Resolve a data need's parameters into long tables, with their units, for `call`."""

import dataclasses
import math
import pathlib
from collections.abc import Mapping
from typing import Any, Sequence

import pandas as pd

from lsff_utils.data_prep import strategies
from lsff_utils.data_prep.inputs import model, spec
from lsff_utils.data_prep.inputs.errors import InputError, Problem
from lsff_utils.data_prep.inputs.model import DataNeed, Source
from lsff_utils.data_prep.inputs.spec import Arm
from lsff_utils.data_prep.strategies import ComputeStrategyError, Strategy

QUINTILES = ("1", "2", "3", "4", "5", "total")
SEXES = ("female", "male")


@dataclasses.dataclass(frozen=True)
class ResolvedNeed:
    """A data need whose parameters are checked and ready for its compute strategy."""

    name: str
    """The data need's name, such as `consumption`."""
    compute_strategy: str
    """The name of the compute strategy to call."""
    parameters: dict[str, pd.DataFrame]
    """Each parameter as a long table of dimension columns and `value`, broadcast."""
    units: dict[str, str]
    """The unit each parameter is given in, from the YAML. `call` converts them."""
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


def _get_dimension_sets(scenarios: Sequence[str]) -> list[tuple[str, tuple[str, ...]]]:
    """Each dimension a value mapping may use, with its full set of labels."""
    return [
        ("wealth_quintile", QUINTILES),
        ("sex", SEXES),
        ("scenario", tuple(str(scenario) for scenario in scenarios)),
    ]


def _to_number(value: Any) -> float:
    """A value as a finite float. Raise ValueError if it is not one."""
    if not model.is_number(value):
        raise ValueError(f"value {value!r} is not a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"value {value!r} is not a finite number")
    return number


def resolve_value(value: Any, scenarios: Sequence[str]) -> pd.DataFrame:
    """A number or a one-dimension mapping as a table of dimension columns and `value`."""
    if model.is_number(value):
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


def resolve_file(inputs_dir: pathlib.Path, relative_path: str) -> pd.DataFrame:
    """A long CSV under `data/` as a table of dimension columns and `value`."""
    where = f"file '{relative_path}'"
    parts = pathlib.PurePosixPath(str(relative_path).replace("\\", "/")).parts
    if len(parts) < 2 or parts[0] != spec.DATA_DIR or ".." in parts:
        raise ValueError(f"{where}: file must be under {spec.DATA_DIR}/")
    path = pathlib.Path(inputs_dir, *parts)
    if not path.is_file():
        raise ValueError(f"{where} does not exist")
    try:
        table = pd.read_csv(path, dtype=str, keep_default_na=False)
    except Exception as error:
        raise ValueError(f"{where} could not be read as CSV: {error}") from error
    if strategies.VALUE not in table.columns:
        raise ValueError(f"{where} has no '{strategies.VALUE}' column")
    dimensions = [str(column) for column in table.columns if column != strategies.VALUE]
    unknown = sorted(set(dimensions) - spec.DIMENSIONS)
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

    def add_problem(self, line: int, message: str) -> None:
        """Record a problem at a line of the data need's file."""
        self.problems.append(Problem(self.need.path, line, message))

    def check_source(self, source: Source) -> bool:
        """Check a source the first time it is used, and return whether it is valid."""
        if source.name not in self.source_ok:
            source_problems = model.check_source(source, self.need.path)
            self.problems.extend(source_problems)
            self.source_ok[source.name] = not source_problems
        return self.source_ok[source.name]

    def resolve_parameter(
        self, parameter: str, reference: str, strategy: Strategy
    ) -> tuple[pd.DataFrame, str] | None:
        """Follow a parameter to its source, and return its table and unit, or None."""
        line = self.need.get_parameter_line(parameter)
        source_name, dot, value_name = reference.partition(".")
        source = self.need.sources.get(source_name)
        if source is None:
            self.add_problem(
                line,
                f"parameter '{parameter}' names source '{source_name}' that does not exist",
            )
            return None
        if not self.check_source(source):
            return None

        named_values = source.fields.get("values")
        if named_values is not None:
            names = [str(key) for key in named_values]
            if not dot:
                example = parameter if parameter in names else names[0]
                self.add_problem(
                    line,
                    f"parameter '{parameter}' names the named set '{source_name}'; name one "
                    f"of its values, such as '{source_name}.{example}'",
                )
                return None
            if value_name not in names:
                self.add_problem(line, f"source '{source_name}' has no value '{value_name}'")
                return None
            key = next(key for key in named_values if str(key) == value_name)
            fields, fields_line = named_values[key], model.get_key_line(
                named_values, key, source.line
            )
        elif dot:
            self.add_problem(line, f"source '{source_name}' has no named values")
            return None
        else:
            fields, fields_line = source.fields, source.line

        try:
            if "file" in fields:
                table = resolve_file(self.inputs_dir, fields["file"])
            else:
                table = resolve_value(fields["value"], self.scenarios)
        except ValueError as error:
            self.add_problem(fields_line, f"source '{source_name}': {error}")
            return None

        unit = str(fields["units"])
        what = value_name if dot else source_name
        if not self._check_unit(
            table, unit, parameter, strategy, source_name, what, fields_line
        ):
            return None

        disallowed = [
            dimension
            for dimension in _get_dimensions(table)
            if dimension not in self.need.need_spec.dimensions
        ]
        for dimension in disallowed:
            self.add_problem(line, f"'{self.need.name}' does not vary by {dimension}")
        if disallowed:
            return None
        return table, unit

    def _check_unit(
        self,
        table: pd.DataFrame,
        unit: str,
        parameter: str,
        strategy: Strategy,
        source_name: str,
        what: str,
        line: int,
    ) -> bool:
        """Whether the unit is known, converts to the strategy's unit, and fits its range."""
        if unit not in strategies.KNOWN_UNITS:
            self.add_problem(line, f"source '{source_name}': unknown unit '{unit}'")
            return False
        if strategy.name == strategies.IDENTITY:
            target = self.need.need_spec.values.get(parameter)
            if target is not None and unit != target:
                self.add_problem(
                    line,
                    f"source '{source_name}' gives '{what}' in {unit}, but data need "
                    f"'{self.need.name}' uses identity, which does not convert units, so it "
                    f"must be given in {target}",
                )
                return False
        else:
            target = strategy.units.get(parameter)
            if target is not None and not strategies.can_convert(unit, target):
                self.add_problem(
                    line,
                    f"source '{source_name}' gives '{what}' in {unit}, but compute strategy "
                    f"'{strategy.name}' expects {target} for parameter '{parameter}'",
                )
                return False
        if target is None:
            return True
        try:
            strategies.convert(table, unit, target, f"source '{source_name}'")
        except ComputeStrategyError as error:
            self.add_problem(line, str(error))
            return False
        return True


def resolve_need(
    need: DataNeed,
    strategies_by_name: dict[str, Strategy],
    inputs_dir: pathlib.Path,
    scenarios: tuple[str, ...],
) -> tuple[ResolvedNeed | None, list[Problem]]:
    """Resolve, check and broadcast a data need's parameters, keeping their units."""
    resolver = _NeedResolver(need, inputs_dir, scenarios)
    strategy_name = need.compute_strategy
    parameters_line = need.get_field_line("parameters")
    strategy = strategies_by_name[strategy_name]

    if strategy.name == strategies.IDENTITY:
        value_names = sorted(need.need_spec.values)
        if sorted(need.parameters) != value_names:
            resolver.add_problem(
                parameters_line,
                f"identity parameters must be the value names of '{need.name}': "
                f"{value_names}, got {sorted(need.parameters)}",
            )
    elif set(need.parameters) != set(strategy.parameters):
        resolver.add_problem(
            parameters_line,
            f"compute strategy '{strategy_name}' takes parameters "
            f"{sorted(strategy.parameters)}, got {sorted(need.parameters)}",
        )

    tables = {}
    units = {}
    for parameter, reference in need.parameters.items():
        resolved = resolver.resolve_parameter(parameter, reference, strategy)
        if resolved is not None:
            tables[parameter], units[parameter] = resolved
    if resolver.problems:
        return None, resolver.problems
    if not tables:
        resolver.add_problem(parameters_line, f"data need '{need.name}' has no parameters")
        return None, resolver.problems

    try:
        tables = broadcast(tables)
    except BroadcastError as error:
        resolver.add_problem(need.get_parameter_line(error.parameter), str(error))
        return None, resolver.problems
    return (
        ResolvedNeed(need.name, strategy_name, tables, units, need.path, need.line),
        resolver.problems,
    )


def resolve_needs(
    parsed: dict[str, dict[str, DataNeed]],
    strategies_by_name: dict[str, Strategy],
    inputs_dir: pathlib.Path,
    arms: Sequence[Arm],
) -> dict[str, dict[str, ResolvedNeed]]:
    """Resolve each data need once, in its own file, by file and then name.

    Raise one InputError with every problem in the sources, files, units, ranges and
    dimensions of the data needs.
    """
    scenarios_by_file = {
        spec.get_arm_file(arm.location, arm.vehicle): arm.scenarios for arm in arms
    }
    resolved: dict[str, dict[str, ResolvedNeed]] = {}
    problems = []
    for display_path, needs in parsed.items():
        scenarios = scenarios_by_file.get(display_path, ())
        resolved[display_path] = {}
        for name, need in needs.items():
            resolved_need, need_problems = resolve_need(
                need, strategies_by_name, inputs_dir, scenarios
            )
            problems.extend(need_problems)
            if resolved_need is not None:
                resolved[display_path][name] = resolved_need
    if problems:
        raise InputError(problems)
    return resolved
