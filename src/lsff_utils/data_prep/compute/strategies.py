"""Compute strategies: describe and call the functions that turn a data need's sources into
its values."""

from __future__ import annotations

import dataclasses
import inspect
import math
from typing import TYPE_CHECKING, Callable, TypeVar

import pandas as pd

if TYPE_CHECKING:
    from typing import Any

UNITS = frozenset(
    {
        "proportion",
        "ratio",
        "g",
        "g/day",
        "mcg DFE/day",
        "mcg/g",
        "mcg DFE/mcg folic acid",
        "g/L",
        "g/(mg/person-day)",
    }
)
CONVERSIONS = {("%", "proportion"): 0.01, ("ppm", "mcg/g"): 1.0, ("g/dL", "g/L"): 10.0}
KNOWN_UNITS = UNITS | {given for given, _ in CONVERSIONS}
_UNIT_RANGES = {
    "proportion": (0.0, 1.0),
    "g": (0.0, math.inf),
    "g/day": (0.0, math.inf),
    "mcg DFE/day": (0.0, math.inf),
    "mcg/g": (0.0, math.inf),
    "mcg DFE/mcg folic acid": (0.0, math.inf),
}
DIMENSIONS = frozenset({"wealth_quintile", "sex", "scenario", "age_start", "age_end"})
"""The dimensions that a data need can vary by."""
IDENTITY = "identity"
VALUE = "value"
VALUE_NAME = "value_name"

StrategyResult = float | pd.Series | dict[str, float] | dict[str, pd.Series]
"""A float or dict of floats per entry, or a Series or dict of Series with whole_mapping."""
StrategyFunction = Callable[..., StrategyResult]
"""A compute strategy function."""
StrategyFunctionT = TypeVar("StrategyFunctionT", bound=StrategyFunction)
"""A compute strategy function, keeping its own signature through the decorator."""


class ComputeStrategyError(ValueError):
    """A compute strategy is defined or called incorrectly."""


@dataclasses.dataclass(frozen=True)
class Parameter:
    """A parameter's values, and the unit they are given in."""

    table: pd.DataFrame
    """A long table of dimension columns and `value`."""
    unit: str
    """The unit the values are given in. `call` converts them to the strategy's unit."""


@dataclasses.dataclass(frozen=True)
class Strategy:
    """A compute strategy and what it expects."""

    name: str
    """The name that data needs give in `compute_strategy`."""
    function: StrategyFunction
    """The function that computes the data need's values."""
    units: dict[str, str]
    """The unit each parameter is converted to before the call, by parameter name, in the
    function's order. Empty for `identity`, which takes any parameters in their own units."""
    whole_mapping: bool
    """Whether the function is called once with Series, not once per entry with floats."""

    @classmethod
    def from_function(cls, name: str, function: StrategyFunction) -> Strategy:
        """A Strategy for a function, with the units and whole_mapping its decorator gave.

        `name` is the name of the function in `strategy_functions`. Raise
        ComputeStrategyError if the decorator leaves out a parameter's unit or gives a
        unit that is not in UNITS. A unit for a name that is not a parameter is dropped.
        """
        units = dict(getattr(function, "units", {}))
        if name != IDENTITY:
            parameter_names = list(inspect.signature(function).parameters)
            missing = [parameter for parameter in parameter_names if parameter not in units]
            if missing:
                raise ComputeStrategyError(
                    f"compute strategy '{name}' has no unit for parameters {missing}. "
                    "Give one in @compute_strategy(units=...)."
                )
            units = {parameter: units[parameter] for parameter in parameter_names}
        unknown = {parameter: unit for parameter, unit in units.items() if unit not in UNITS}
        if unknown:
            raise ComputeStrategyError(
                f"compute strategy '{name}' gives units {unknown} that are not in: "
                f"{', '.join(sorted(UNITS))}."
            )
        return cls(name, function, units, bool(getattr(function, "whole_mapping", False)))

    @property
    def parameter_names(self) -> list[str]:
        """The names of the function's parameters. Empty for `identity`."""
        return list(self.units)

    @property
    def docstring(self) -> str:
        """The function's docstring, or an empty string."""
        return inspect.getdoc(self.function) or ""

    @property
    def summary(self) -> str:
        """The first line of the function's docstring."""
        return self.docstring.split("\n", 1)[0]

    def call(self, parameters: dict[str, Parameter]) -> pd.DataFrame:
        """Convert the parameters to the strategy's units, call it, and return a long table.

        The parameters must already be validated, as loading the inputs does. identity takes
        each parameter in its own unit.
        """
        where = f"compute strategy '{self.name}'"
        converted = {
            name: _convert(
                parameter.table,
                parameter.unit,
                parameter.unit if self.name == IDENTITY else self.units[name],
                f"{where}: parameter '{name}'",
            )
            for name, parameter in parameters.items()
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
) -> Callable[[StrategyFunctionT], StrategyFunctionT]:
    """Give a strategy function its parameter units, and whether it takes whole mappings."""

    def decorate(function: StrategyFunctionT) -> StrategyFunctionT:
        """Attach the units and whole_mapping, and return the function unchanged."""
        setattr(function, "units", dict(units))
        setattr(function, "whole_mapping", whole_mapping)
        return function

    return decorate


class StrategyRegistry:
    """Every compute strategy in `strategy_functions`, built at pipeline start."""

    def __init__(self) -> None:
        """Build a Strategy for each public function that `strategy_functions` defines."""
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
        from lsff_utils.data_prep.compute import strategy_functions as module

        return {
            name: Strategy.from_function(name, member)
            for name, member in vars(module).items()
            if inspect.isfunction(member)
            and member.__module__ == module.__name__
            and not name.startswith("_")
        }


def can_convert(given: str, expected: str) -> bool:
    """Whether values in the given unit can be converted to the expected unit."""
    return given == expected or (given, expected) in CONVERSIONS


def _convert(table: pd.DataFrame, given: str, expected: str, where: str) -> pd.DataFrame:
    """The table converted from the given unit to the expected one, and range-checked.

    The units must already be validated: `can_convert(given, expected)` must be true.
    """
    converted = table.copy()
    if given != expected:
        converted[VALUE] = converted[VALUE] * CONVERSIONS[(given, expected)]
    _check_range(converted, expected, where)
    return converted


def _check_range(table: pd.DataFrame, unit: str, where: str) -> None:
    """Raise if a value is outside its unit's range in _UNIT_RANGES. Other units have none."""
    if unit not in _UNIT_RANGES or VALUE not in table.columns:
        return
    low, high = _UNIT_RANGES[unit]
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
    result: Any, index: pd.Index, parameter_dimensions: list[str], where: str
) -> pd.DataFrame:
    """A whole_mapping result as a long table, with its dimension columns sorted by name.

    `index` and `parameter_dimensions` are the entries and the dimensions of the parameters.
    Each Series of the result is indexed by those dimensions, and by any of DIMENSIONS that
    it adds, in any order.

    Raise ComputeStrategyError unless every Series has the same dimensions, is finite, and
    has one value for each entry of the parameters and each combination of the dimensions
    that it adds, such as an age group.
    """
    # The result is a dict with values
    if not isinstance(result, dict) or not result:
        raise ComputeStrategyError(
            f"{where} must return a Series or a non-empty dict of Series."
        )
    frames = []
    for value_name, series in result.items():
        # Each value is a Series with rows
        if not isinstance(series, pd.Series) or series.empty:
            raise ComputeStrategyError(
                f"{where} must return a Series with at least one value for '{value_name}'."
            )
        # Every number is finite
        if not pd.api.types.is_numeric_dtype(series) or not series.map(math.isfinite).all():
            raise ComputeStrategyError(
                f"{where} returned non-finite values for '{value_name}'."
            )
        frame = series.astype(float).rename(VALUE).to_frame()
        # The index has no name when there are no dimensions
        frame = frame.reset_index(drop=series.index.names == [None])
        frames.append(frame.assign(**{VALUE_NAME: value_name}))
    long = pd.concat(frames, ignore_index=True)

    dimensions = sorted(set(long.columns) - {VALUE_NAME, VALUE})
    # Every Series has the same dimensions. One that a Series does not have is blank here
    if set(parameter_dimensions) - set(dimensions) or long[dimensions].isna().any(axis=None):
        raise ComputeStrategyError(
            f"{where} must return every Series indexed by {parameter_dimensions} and by the "
            f"same added dimensions. The Series have {dimensions}."
        )
    added = [name for name in dimensions if name not in parameter_dimensions]
    # Added dimensions are known
    if set(added) - DIMENSIONS:
        raise ComputeStrategyError(
            f"{where} adds dimensions {sorted(set(added) - DIMENSIONS)} that are not in: "
            f"{', '.join(sorted(DIMENSIONS))}."
        )
    # No row is repeated
    if long.duplicated([*dimensions, VALUE_NAME]).any():
        raise ComputeStrategyError(
            f"{where} returned more than one value for the same {[*dimensions, VALUE_NAME]}."
        )
    if parameter_dimensions:
        wide = long.pivot(
            index=parameter_dimensions, columns=[VALUE_NAME, *added], values=VALUE
        )
        # No row is missing or extra
        if not wide.index.equals(index) or wide.isna().any(axis=None):
            raise ComputeStrategyError(
                f"{where} must return a value for every entry of its parameters and every "
                f"combination of the dimensions that it adds ({added}), and no others."
            )
    return long[[*dimensions, VALUE_NAME, VALUE]]
