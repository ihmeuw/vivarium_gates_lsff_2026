"""Compute strategies: describe and call the functions that turn a data need's sources into
its values."""

import dataclasses
import inspect
import math
from typing import Any, Callable

import pandas as pd

UNITS = frozenset({"proportion", "ratio", "g/day", "mcg/g", "g/L", "g/(mg/person-day)"})
CONVERSIONS = {("%", "proportion"): 0.01, ("ppm", "mcg/g"): 1.0, ("g/dL", "g/L"): 10.0}
KNOWN_UNITS = UNITS | {given for given, _ in CONVERSIONS}
UNIT_RANGES = {"proportion": (0.0, 1.0), "g/day": (0.0, math.inf), "mcg/g": (0.0, math.inf)}
IDENTITY = "identity"
VALUE = "value"
VALUE_NAME = "value_name"

StrategyResult = float | pd.Series | dict[str, float] | dict[str, pd.Series]
"""A float or dict of floats per entry, or a Series or dict of Series with whole_mapping."""
StrategyFunction = Callable[..., StrategyResult]
"""A compute strategy function."""


class ComputeStrategyError(ValueError):
    """A compute strategy is defined or called incorrectly."""


@dataclasses.dataclass(frozen=True)
class Strategy:
    """A compute strategy and what it expects."""

    name: str
    """The function's name, which data needs give in `compute_strategy`."""
    function: StrategyFunction
    """The function that computes the data need's values."""
    parameters: tuple[str, ...]
    """The names of the function's parameters. Empty for `identity`, which takes any names."""
    units: dict[str, str]
    """The unit each parameter is converted to before the call, by parameter name."""
    whole_mapping: bool
    """Whether the function is called once with Series, not once per entry with floats."""

    @classmethod
    def from_function(cls, function: StrategyFunction) -> "Strategy":
        """A Strategy for a function, with the units and whole_mapping its decorator gave."""
        name = function.__name__
        parameters = () if name == IDENTITY else tuple(inspect.signature(function).parameters)
        return cls(
            name,
            function,
            parameters,
            dict(getattr(function, "units", {})),
            bool(getattr(function, "whole_mapping", False)),
        )

    @property
    def docstring(self) -> str:
        """The function's docstring, or an empty string."""
        return inspect.getdoc(self.function) or ""

    @property
    def summary(self) -> str:
        """The first line of the function's docstring."""
        return self.docstring.split("\n", 1)[0]

    def call(
        self, parameters: dict[str, pd.DataFrame], units: dict[str, str]
    ) -> pd.DataFrame:
        """Convert the tables to the strategy's units, call it, and return a long table."""
        where = f"compute strategy '{self.name}'"
        if self.name != IDENTITY and set(parameters) != set(self.parameters):
            raise ComputeStrategyError(
                f"{where} takes parameters {sorted(self.parameters)}, "
                f"got {sorted(parameters)}."
            )
        if not parameters:
            raise ComputeStrategyError(f"{where} was called with no parameters.")
        if set(units) != set(parameters):
            raise ComputeStrategyError(
                f"{where}: units given for {sorted(units)}, but the parameters are "
                f"{sorted(parameters)}."
            )
        targets = _get_target_units(self, units, where)
        converted = {
            parameter: convert(
                table,
                units[parameter],
                targets[parameter],
                f"{where}: parameter '{parameter}'",
            )
            for parameter, table in parameters.items()
        }

        dims, table = _align(converted, where)
        if self.whole_mapping:
            series = {name: table[name] for name in table.columns}
            result = self.function(**series)
            if isinstance(result, pd.Series):
                result = {VALUE: result}
            return _convert_mapping_to_long(result, table.index, dims, where)

        rows = []
        keys = None
        for index, row in table.iterrows():
            result = self.function(**{name: float(value) for name, value in row.items()})
            if isinstance(result, (int, float)):
                result = {VALUE: result}
            _check_values(result, where)
            if keys is None:
                keys = list(result)
            elif list(result) != keys:
                raise ComputeStrategyError(
                    f"{where} returned {list(result)} for one entry and {keys} for another."
                )
            key = index if isinstance(index, tuple) else (index,)
            for value_name, value in result.items():
                rows.append((*(key if dims else ()), value_name, float(value)))
        return pd.DataFrame(rows, columns=[*dims, VALUE_NAME, VALUE])


def compute_strategy(
    *, units: dict[str, str], whole_mapping: bool = False
) -> Callable[[StrategyFunction], StrategyFunction]:
    """Give a strategy function its parameter units, and whether it takes whole mappings."""

    def decorate(function: StrategyFunction) -> StrategyFunction:
        """Attach the units and whole_mapping, and return the function unchanged."""
        setattr(function, "units", dict(units))
        setattr(function, "whole_mapping", whole_mapping)
        return function

    return decorate


class StrategyRegistry:
    """Every compute strategy in the compute strategies module, built at pipeline start."""

    def __init__(self) -> None:
        """Build a Strategy for each public function the compute strategies module defines."""
        self._strategies = self._load_strategies()
        """Each strategy by name, which data needs give in `compute_strategy`."""

    def has_strategy(self, name: str) -> bool:
        """Return whether a strategy with this name exists."""
        return name in self._strategies

    def get_strategy(self, name: str) -> Strategy:
        """Return the strategy with this name. Raise KeyError if no strategy has it."""
        return self._strategies[name]

    def get_strategy_names(self) -> list[str]:
        """Return the name of every strategy, sorted."""
        return sorted(self._strategies)

    @staticmethod
    def _load_strategies() -> dict[str, Strategy]:
        """A Strategy for each public function defined in the module. Imports are left out."""
        from lsff_utils.data_prep import compute_strategies as module

        return {
            name: Strategy.from_function(member)
            for name, member in vars(module).items()
            if inspect.isfunction(member)
            and member.__module__ == module.__name__
            and not name.startswith("_")
        }


def _get_target_units(
    strategy: Strategy, units: dict[str, str], where: str
) -> dict[str, str]:
    """The unit the strategy takes each parameter in. identity takes them as given."""
    if strategy.name == IDENTITY:
        not_final = {
            parameter: unit for parameter, unit in units.items() if unit not in UNITS
        }
        if not_final:
            raise ComputeStrategyError(
                f"{where} does not convert units, so {not_final} must be given in one of: "
                f"{', '.join(sorted(UNITS))}."
            )
        return units
    missing = sorted(set(units) - set(strategy.units))
    if missing:
        raise ComputeStrategyError(
            f"{where} has no unit for parameters {missing}. "
            "Give one in @compute_strategy(units=...)."
        )
    return strategy.units


def can_convert(given: str, expected: str) -> bool:
    """Whether values in the given unit can be converted to the expected unit."""
    return given == expected or (given, expected) in CONVERSIONS


def convert(table: pd.DataFrame, given: str, expected: str, where: str) -> pd.DataFrame:
    """The table converted from the given unit to the expected one, and range-checked."""
    if given not in KNOWN_UNITS:
        raise ComputeStrategyError(
            f"{where}: unknown unit '{given}'. Known units: {', '.join(sorted(KNOWN_UNITS))}."
        )
    if expected not in UNITS:
        raise ComputeStrategyError(
            f"{where}: unknown target unit '{expected}'. Known: {', '.join(sorted(UNITS))}."
        )
    if not can_convert(given, expected):
        raise ComputeStrategyError(f"{where}: cannot convert {given} to {expected}.")
    converted = table.copy()
    if given != expected:
        converted[VALUE] = converted[VALUE] * CONVERSIONS[(given, expected)]
    _check_range(converted, expected, where)
    return converted


def _check_range(table: pd.DataFrame, unit: str, where: str) -> None:
    """Raise if a value is outside its unit's range in UNIT_RANGES. Other units have none."""
    if unit not in UNIT_RANGES or VALUE not in table.columns:
        return
    low, high = UNIT_RANGES[unit]
    values = table[VALUE]
    out_of_range = values[(values < low) | (values > high)]
    if out_of_range.empty:
        return
    allowed = f"{low:g} or more" if high == math.inf else f"{low:g} to {high:g}"
    raise ComputeStrategyError(
        f"{where}: values {sorted(out_of_range.astype(float))} are out of range for {unit} "
        f"({allowed})."
    )


def _align(parameters: dict[str, pd.DataFrame], where: str) -> tuple[list[str], pd.DataFrame]:
    """The shared dimensions, and a table with one column per parameter indexed by them."""
    dims = None
    columns = {}
    for name, frame in parameters.items():
        if VALUE not in frame.columns:
            raise ComputeStrategyError(
                f"{where}: parameter '{name}' has no '{VALUE}' column."
            )
        these = sorted(column for column in frame.columns if column != VALUE)
        if dims is None:
            dims = these
        elif these != dims:
            raise ComputeStrategyError(
                f"{where}: parameters have different dimensions ({dims} and {these} for "
                f"'{name}'). Broadcast them before calling."
            )
        if not these and len(frame) != 1:
            raise ComputeStrategyError(
                f"{where}: parameter '{name}' has no dimensions but {len(frame)} rows."
            )
        series = (
            frame.set_index(these)[VALUE] if these else frame[VALUE].reset_index(drop=True)
        )
        if series.index.has_duplicates:
            raise ComputeStrategyError(
                f"{where}: parameter '{name}' repeats a dimension entry."
            )
        columns[name] = series

    first = next(iter(columns.values())).index
    for name, series in columns.items():
        if not series.index.sort_values().equals(first.sort_values()):
            raise ComputeStrategyError(
                f"{where}: parameter '{name}' does not have the same entries as the others. "
                "Broadcast them before calling."
            )
    table = pd.DataFrame(columns).sort_index()
    return dims or [], table


def _check_values(result: Any, where: str) -> None:
    """Raise unless a per-entry result is a non-empty dict of finite numbers."""
    if not isinstance(result, dict) or not result:
        raise ComputeStrategyError(
            f"{where} must return a number or a non-empty dict of values."
        )
    for key, value in result.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ComputeStrategyError(
                f"{where} returned a non-number for '{key}': {value!r}."
            )
        if not math.isfinite(value):
            raise ComputeStrategyError(f"{where} returned {value} for '{key}'.")


def _convert_mapping_to_long(
    result: Any, index: pd.Index, dims: list[str], where: str
) -> pd.DataFrame:
    """A whole_mapping result as a long table. Raise unless it covers every entry."""
    if not isinstance(result, dict) or not result:
        raise ComputeStrategyError(
            f"{where} must return a Series or a non-empty dict of Series."
        )
    frames = []
    for value_name, series in result.items():
        if not isinstance(series, pd.Series) or series.index.names != index.names:
            raise ComputeStrategyError(
                f"{where} must return a Series indexed by {dims} for '{value_name}'."
            )
        if not series.index.sort_values().equals(index):
            raise ComputeStrategyError(
                f"{where} must return a value for every entry of its parameters for "
                f"'{value_name}'."
            )
        if not pd.api.types.is_numeric_dtype(series) or not series.map(math.isfinite).all():
            raise ComputeStrategyError(
                f"{where} returned non-finite values for '{value_name}'."
            )
        frame = series.rename(VALUE).astype(float).to_frame()
        frame = frame.reset_index() if dims else frame.reset_index(drop=True)
        frame.insert(len(dims), VALUE_NAME, value_name)
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)
