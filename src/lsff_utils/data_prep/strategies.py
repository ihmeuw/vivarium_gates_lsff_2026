"""Compute strategies: register, describe and call the functions that turn a data need's
sources into its values."""

import dataclasses
import importlib
import inspect
import math
from typing import Any, Callable, get_type_hints

import pandas as pd

UNITS = frozenset({"proportion", "ratio", "g/day", "mcg/g", "g/L", "g/(mg/person-day)"})
VALUE = "value"
VALUE_NAME = "value_name"


class ComputeStrategyError(ValueError):
    pass


@dataclasses.dataclass(frozen=True)
class Strategy:
    name: str
    function: Callable[..., Any]
    parameters: dict[str, Any]
    units: dict[str, str]
    whole_mapping: bool
    any_parameters: bool = False

    @property
    def docstring(self) -> str:
        return inspect.getdoc(self.function) or ""

    @property
    def summary(self) -> str:
        return self.docstring.split("\n", 1)[0]


class StrategyRegistry:
    def __init__(self) -> None:
        self._strategies: dict[str, Strategy] = {
            "identity": Strategy(
                "identity", identity, {}, {}, whole_mapping=False, any_parameters=True
            )
        }

    def compute_strategy(
        self,
        function: Callable[..., Any] | None = None,
        *,
        units: dict[str, str] | None = None,
        whole_mapping: bool = False,
    ) -> Any:
        def decorate(decorated: Callable[..., Any]) -> Callable[..., Any]:
            self.register(decorated, units=units, whole_mapping=whole_mapping)
            return decorated

        return decorate(function) if function is not None else decorate

    def register(
        self,
        function: Callable[..., Any],
        *,
        units: dict[str, str] | None = None,
        whole_mapping: bool = False,
    ) -> Strategy:
        name = function.__name__
        where = f"compute strategy '{name}'"
        if name in self._strategies:
            raise ComputeStrategyError(f"{where} is already registered.")
        _check_docstring(function, where)
        parameters = _typed_parameters(function, where)
        units = dict(units or {})
        _check_units(units, parameters, where)

        strategy = Strategy(name, function, parameters, units, whole_mapping)
        self._strategies[name] = strategy
        return strategy

    def names(self) -> list[str]:
        return sorted(self._strategies)

    def get(self, name: str) -> Strategy:
        if name in self._strategies:
            return self._strategies[name]
        raise ComputeStrategyError(
            f"Unknown compute strategy '{name}'. Known strategies: {', '.join(self.names())}."
        )

    def call(self, name: str, parameters: dict[str, pd.DataFrame]) -> pd.DataFrame:
        strategy = self.get(name)
        where = f"compute strategy '{name}'"
        if not strategy.any_parameters and set(parameters) != set(strategy.parameters):
            raise ComputeStrategyError(
                f"{where} takes parameters {sorted(strategy.parameters)}, "
                f"got {sorted(parameters)}."
            )
        if not parameters:
            raise ComputeStrategyError(f"{where} was called with no parameters.")

        dims, table = _align(parameters, where)
        if strategy.whole_mapping:
            series = {name: table[name] for name in table.columns}
            result = strategy.function(**series)
            return _long_from_mapping(result, table.index, dims, where)

        rows = []
        keys = None
        for index, row in table.iterrows():
            result = strategy.function(**{name: float(value) for name, value in row.items()})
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


def _check_docstring(function: Callable[..., Any], where: str) -> None:
    if not inspect.getdoc(function):
        raise ComputeStrategyError(
            f"{where} needs a docstring that starts with a summary line."
        )


def _typed_parameters(function: Callable[..., Any], where: str) -> dict[str, Any]:
    hints = get_type_hints(function)
    if "return" not in hints:
        raise ComputeStrategyError(f"{where} needs a return type hint.")

    signature_parameters = list(inspect.signature(function).parameters.values())
    for parameter in signature_parameters:
        if parameter.kind is inspect.Parameter.VAR_POSITIONAL:
            raise ComputeStrategyError(f"{where} cannot take *{parameter.name}.")
        if parameter.kind is inspect.Parameter.VAR_KEYWORD:
            raise ComputeStrategyError(
                f"{where} cannot take **{parameter.name}. Name every parameter."
            )
    untyped = [
        parameter.name for parameter in signature_parameters if parameter.name not in hints
    ]
    if untyped:
        raise ComputeStrategyError(f"{where}: parameters {untyped} need type hints.")
    return {parameter.name: hints[parameter.name] for parameter in signature_parameters}


def _check_units(units: dict[str, str], parameters: dict[str, Any], where: str) -> None:
    unknown = sorted(set(units) - set(parameters))
    if unknown:
        raise ComputeStrategyError(f"{where}: units given for unknown parameters {unknown}.")
    missing = sorted(set(parameters) - set(units))
    if missing:
        raise ComputeStrategyError(f"{where}: no unit given for parameters {missing}.")
    bad_units = {
        parameter_name: unit for parameter_name, unit in units.items() if unit not in UNITS
    }
    if bad_units:
        raise ComputeStrategyError(
            f"{where}: unknown units {bad_units}. Known units: {', '.join(sorted(UNITS))}."
        )


def _align(parameters: dict[str, pd.DataFrame], where: str) -> tuple[list[str], pd.DataFrame]:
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
    if not isinstance(result, dict) or not result:
        raise ComputeStrategyError(f"{where} must return a non-empty dict of values.")
    for key, value in result.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ComputeStrategyError(
                f"{where} returned a non-number for '{key}': {value!r}."
            )
        if not math.isfinite(value):
            raise ComputeStrategyError(f"{where} returned {value} for '{key}'.")


def _long_from_mapping(
    result: Any, index: pd.Index, dims: list[str], where: str
) -> pd.DataFrame:
    if not isinstance(result, dict) or not result:
        raise ComputeStrategyError(f"{where} must return a non-empty dict of Series.")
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


def identity(**values: float) -> dict[str, float]:
    """Return each parameter unchanged as the data need's value of the same name."""
    return dict(values)


_REGISTRY = StrategyRegistry()
compute_strategy = _REGISTRY.compute_strategy


def get_registry() -> StrategyRegistry:
    """The registry with every strategy in compute_strategies.py."""
    importlib.import_module("lsff_utils.data_prep.compute_strategies")
    return _REGISTRY
