"""Check the content of one data need: its fields, its sources and its parameters.

The parser calls these checks before it builds a DataNeed. Each check adds its problems
to a ProblemCollector. The checks of a file as a whole are in the parser, and the checks
of values and files are in the resolve stage.
"""

from __future__ import annotations

import dataclasses
import datetime
import math
from collections.abc import Mapping
from typing import TYPE_CHECKING

from lsff_utils.data_prep import strategies
from lsff_utils.data_prep.inputs import reader
from lsff_utils.data_prep.inputs.data_need import ParameterReference

if TYPE_CHECKING:
    from collections.abc import Collection
    from typing import Any, Callable

    from lsff_utils.data_prep.inputs.data_need import DataNeedKind, Source
    from lsff_utils.data_prep.inputs.errors import ProblemCollector
    from lsff_utils.data_prep.strategies import Strategy, StrategyRegistry

SOURCE_KINDS = ("value", "values", "file", "gates_foundation", "lit", "hces", "dhs")
VALUE_KINDS = ("value", "file")
UNSUPPORTED_KINDS = ("gates_foundation", "lit", "hces", "dhs")


def _is_number(value: Any) -> bool:
    """Whether a value is an int or a float, and not a bool."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    """Whether a value is a number, and not infinity or NaN."""
    return _is_number(value) and math.isfinite(value)


def _is_any_value(value: Any) -> bool:
    """Every value is accepted."""
    return True


def _is_string(value: Any) -> bool:
    """Whether a value is a string."""
    return isinstance(value, str)


def _is_date_or_string(value: Any) -> bool:
    """Whether a value is a date or a string."""
    return isinstance(value, (str, datetime.date))


def _is_number_or_string(value: Any) -> bool:
    """Whether a value is a number or a string."""
    return isinstance(value, str) or _is_number(value)


def _is_string_mapping(value: Any) -> bool:
    """Whether a value is a mapping whose values are all strings."""
    return isinstance(value, Mapping) and all(
        isinstance(entry, str) for entry in value.values()
    )


def _is_mapping_of_mappings(value: Any) -> bool:
    """Whether a value is a mapping whose values are all mappings."""
    return isinstance(value, Mapping) and all(
        isinstance(entry, Mapping) for entry in value.values()
    )


@dataclasses.dataclass(frozen=True)
class FieldType:
    """The type that a field must have."""

    matches: Callable[[Any], bool]
    """Whether a value has this type."""
    description: str
    """The type in words, for the problem message, such as `a string`."""
    json_schema: dict[str, Any]
    """The type as a JSON Schema, for the schemas that editors read. An editor reads a
    date as a string. For a mapping of mappings, this gives the type of the outer mapping
    only: the schema module adds the rules of its entries."""


_STRING_SCHEMA = {"type": "string"}
_MAPPING_SCHEMA = {"type": "object"}

_ANY = FieldType(_is_any_value, "any value", {})
_STRING = FieldType(_is_string, "a string", _STRING_SCHEMA)
_DATE_OR_STRING = FieldType(_is_date_or_string, "a date or a string", _STRING_SCHEMA)
_NUMBER_OR_STRING = FieldType(
    _is_number_or_string, "a number or a string", {"type": ["number", "string"]}
)
_VALUE = FieldType(
    _is_finite_number,
    "a finite number; give a table in a CSV with 'file'",
    {"type": "number"},
)

NEED_TYPES: dict[str, FieldType] = {
    "reason": _STRING,
    "decider": _STRING,
    "date_of_decision": _DATE_OR_STRING,
    "compute_strategy": _STRING,
    "parameters": FieldType(
        _is_string_mapping,
        "a mapping of parameter name to source name",
        {"type": "object", "additionalProperties": _STRING_SCHEMA},
    ),
    "sources": FieldType(
        _is_mapping_of_mappings, "a mapping of source name to mapping", _MAPPING_SCHEMA
    ),
}

SOURCE_TYPES: dict[str, FieldType] = {
    "citation": _STRING,
    "year": _NUMBER_OR_STRING,
    "units": _STRING,
    **{kind: _ANY for kind in SOURCE_KINDS},
    "value": _VALUE,
    "values": FieldType(
        _is_mapping_of_mappings,
        "a mapping of value name to its value and units",
        _MAPPING_SCHEMA,
    ),
    "file": _STRING,
}

NAMED_VALUE_TYPES: dict[str, FieldType] = {
    "value": _VALUE,
    "file": _STRING,
    "units": _STRING,
}


def check_need_fields(
    display_path: str,
    name: str,
    body: Mapping[Any, Any],
    line: int,
    problems: ProblemCollector,
) -> bool:
    """Add the field and type problems of one data need. Every field is required.

    `body` is the data need's mapping as loaded, and `line` is the line of the data need's
    key. Return whether the fields have no problems.
    """
    return _check_fields(
        display_path=display_path,
        mapping=body,
        line=line,
        owner=f"data need '{name}'",
        field_types=NEED_TYPES,
        required=tuple(NEED_TYPES),
        problems=problems,
    )


def _check_fields(
    display_path: str,
    mapping: Mapping[Any, Any],
    line: int,
    owner: str,
    field_types: dict[str, FieldType],
    required: tuple[str, ...],
    problems: ProblemCollector,
) -> bool:
    """Add a problem for each unknown, wrongly typed and missing field.

    `owner` is like "source 'nfcms'". Return whether the fields have no problems.
    """
    count = problems.count
    for field, value in mapping.items():
        field_line = reader.get_key_line(mapping, field, line)
        # Each field must be one that the owner can have
        if field not in field_types:
            problems.add(display_path, field_line, f"unknown field '{field}' in {owner}")
            continue
        # Each field must have the type that the table gives for it
        field_type = field_types[field]
        if not field_type.matches(value):
            message = f"'{field}' of {owner} must be {field_type.description}"
            problems.add(display_path, field_line, message)
    # Each required field must be present
    for field in required:
        if field not in mapping:
            problems.add(display_path, line, f"{owner} is missing '{field}'")
    return problems.count == count


def check_strategy(
    display_path: str,
    body: Mapping[Any, Any],
    line: int,
    registry: StrategyRegistry,
    problems: ProblemCollector,
) -> bool:
    """Add a problem if a data need names a compute strategy that does not exist.

    `body` is the data need's mapping as loaded, and `line` is the line of the data need's
    key. Return whether the strategy exists.
    """
    strategy_name = body["compute_strategy"]
    if registry.has_strategy(strategy_name):
        return True
    strategy_line = reader.get_key_line(body, "compute_strategy", line)
    problems.add(display_path, strategy_line, f"unknown compute strategy '{strategy_name}'")
    return False


def check_source(
    name: str,
    body: Mapping[Any, Any],
    line: int,
    display_path: str,
    problems: ProblemCollector,
) -> bool:
    """Add the field, type, kind and units problems of one source.

    `body` is the source's mapping as loaded, and `line` is the line of the source's key.
    Return whether the source has no problems.
    """
    count = problems.count
    owner = f"source '{name}'"
    # The fields of a source must be known and of the right type, with a citation
    _check_fields(
        display_path=display_path,
        mapping=body,
        line=line,
        owner=owner,
        field_types=SOURCE_TYPES,
        required=("citation",),
        problems=problems,
    )
    # A source must give its data in exactly one way
    kinds = [kind for kind in SOURCE_KINDS if kind in body]
    if len(kinds) != 1:
        message = f"{owner} needs exactly one of {', '.join(SOURCE_KINDS)}"
        problems.add(display_path, line, message)
    # Only `value`, `values` and `file` are supported so far
    elif kinds[0] in UNSUPPORTED_KINDS:
        message = f"'{kinds[0]}' sources are not supported yet"
        problems.add(display_path, line, message)
    # A number or a file must have a unit
    elif kinds[0] in VALUE_KINDS and "units" not in body:
        problems.add(display_path, line, f"{owner} is missing 'units'")
    # The unit of a number or a file must be a known unit
    elif kinds[0] in VALUE_KINDS:
        _check_unit_is_known(
            fields=body,
            source_name=name,
            display_path=display_path,
            line=line,
            problems=problems,
        )
    # Each entry under `values` must be a valid value. For `values` of another shape,
    # _check_fields above reported the problem
    elif kinds[0] == "values" and _is_mapping_of_mappings(body["values"]):
        _check_named_values(
            source_name=name,
            body=body,
            line=line,
            display_path=display_path,
            problems=problems,
        )
    return problems.count == count


def _check_unit_is_known(
    fields: Mapping[Any, Any],
    source_name: str,
    display_path: str,
    line: int,
    problems: ProblemCollector,
) -> None:
    """Add a problem if the `units` of a source or of a named value is not a known unit.

    Whether the unit fits the parameter that uses it is checked in _check_parameter_unit.
    """
    unit = fields.get("units")
    # For `units` that is not a string, _check_fields reported the problem
    if isinstance(unit, str) and unit not in strategies.KNOWN_UNITS:
        problems.add(display_path, line, f"source '{source_name}': unknown unit '{unit}'")


def _check_named_values(
    source_name: str,
    body: Mapping[Any, Any],
    line: int,
    display_path: str,
    problems: ProblemCollector,
) -> None:
    """Add the problems of the entries under a source's `values`.

    `body` is the source's mapping as loaded, and `line` is the line of the source's key.
    Each entry needs its own units. `values` must be a mapping whose entries are mappings.
    """
    # The units go under each value, not on the source
    if "units" in body:
        units_line = reader.get_key_line(body, "units", line)
        message = f"'units' of source '{source_name}' goes under each of its values"
        problems.add(display_path, units_line, message)
        return
    # A source with named values must have at least one value
    values = body["values"]
    if not values:
        values_line = reader.get_key_line(body, "values", line)
        message = f"'values' of source '{source_name}' is empty; give at least one value"
        problems.add(display_path, values_line, message)
        return
    for value_name, entry in values.items():
        entry_line = reader.get_key_line(values, value_name, line)
        owner = f"value '{value_name}' of source '{source_name}'"
        # The fields of a value must be known and of the right type, with units
        _check_fields(
            display_path=display_path,
            mapping=entry,
            line=entry_line,
            owner=owner,
            field_types=NAMED_VALUE_TYPES,
            required=("units",),
            problems=problems,
        )
        # A value must be either a number or a file
        kinds = [kind for kind in VALUE_KINDS if kind in entry]
        if len(kinds) != 1:
            message = f"{owner} needs exactly one of {', '.join(VALUE_KINDS)}"
            problems.add(display_path, entry_line, message)
        # The unit of a value must be a known unit
        _check_unit_is_known(
            fields=entry,
            source_name=source_name,
            display_path=display_path,
            line=entry_line,
            problems=problems,
        )


def check_parameters(
    display_path: str,
    need_name: str,
    need_kind: DataNeedKind,
    parameters: Mapping[Any, Any],
    parameters_line: int,
    sources: Mapping[str, Source],
    invalid_source_names: Collection[str],
    strategy: Strategy,
    problems: ProblemCollector,
) -> None:
    """Add the problems of a data need's parameters: names, references and units.

    `parameters` is the data need's `parameters` field, and `parameters_line` is its line.
    `sources` is the data need's sources that have no problems of their own, by name.
    `invalid_source_names` is the names of its other sources.

    The names must be the ones that the strategy takes. A reference such as `nfcms_2021`
    names a source that has one value. A reference such as `nfcms_2021.mean` names one
    value of a source that has named values. A reference to a source that has problems of
    its own is not checked further. The unit of the value that a reference names must fit
    the parameter.
    """
    # The parameter names must be the ones that the strategy takes
    _check_parameter_names(
        display_path=display_path,
        need_name=need_name,
        need_kind=need_kind,
        parameters=parameters,
        parameters_line=parameters_line,
        strategy=strategy,
        problems=problems,
    )
    for parameter, text in parameters.items():
        line = reader.get_key_line(parameters, parameter, parameters_line)
        reference = ParameterReference.from_text(str(text), line)
        source_name = reference.source_name
        # A reference to a source that has its own problems is not checked further
        if source_name in invalid_source_names:
            continue
        # A reference must name a source of the data need
        source = sources.get(source_name)
        if source is None:
            message = (
                f"parameter '{parameter}' names source '{source_name}' that does not exist"
            )
            problems.add(display_path, line, message)
            continue

        # A source has either one value or named values. A reference names a value after
        # a dot, which fits only a source with named values.
        value_names = source.value_names
        has_named_values = bool(value_names)
        names_a_value = reference.value_name is not None
        # A reference to a source with named values must name one of them
        if has_named_values and not names_a_value:
            example = parameter if str(parameter) in value_names else value_names[0]
            message = (
                f"parameter '{parameter}' names the named set '{source_name}'; name one "
                f"of its values, such as '{source_name}.{example}'"
            )
            problems.add(display_path, line, message)
        # A reference to a source with one value must not name a value
        elif names_a_value and not has_named_values:
            message = f"source '{source_name}' has no named values"
            problems.add(display_path, line, message)
        # The value that a reference names must exist in the source
        elif names_a_value and reference.value_name not in value_names:
            message = f"source '{source_name}' has no value '{reference.value_name}'"
            problems.add(display_path, line, message)
        # The unit of the value must fit the parameter
        else:
            _check_parameter_unit(
                display_path=display_path,
                need_name=need_name,
                need_kind=need_kind,
                parameter=str(parameter),
                source=source,
                value_name=reference.value_name,
                strategy=strategy,
                problems=problems,
            )


def _check_parameter_names(
    display_path: str,
    need_name: str,
    need_kind: DataNeedKind,
    parameters: Mapping[Any, Any],
    parameters_line: int,
    strategy: Strategy,
    problems: ProblemCollector,
) -> None:
    """Add a problem if a data need's parameter names are not the ones its strategy takes.

    `parameters` is the data need's `parameters` field, and `parameters_line` is its line.
    The identity strategy takes the value names of the data need kind. Every other
    strategy takes the parameters of its function.
    """
    names = sorted(str(parameter) for parameter in parameters)
    # The identity strategy takes the value names of the data need kind
    if strategy.name == strategies.IDENTITY:
        value_names = sorted(need_kind.value_names)
        if names != value_names:
            message = (
                f"identity parameters must be the value names of '{need_name}': "
                f"{value_names}, got {names}"
            )
            problems.add(display_path, parameters_line, message)
    # Every other strategy takes the parameters of its function
    elif set(names) != set(strategy.parameter_names):
        message = (
            f"compute strategy '{strategy.name}' takes parameters "
            f"{sorted(strategy.parameter_names)}, got {names}"
        )
        problems.add(display_path, parameters_line, message)


def _check_parameter_unit(
    display_path: str,
    need_name: str,
    need_kind: DataNeedKind,
    parameter: str,
    source: Source,
    value_name: str | None,
    strategy: Strategy,
    problems: ProblemCollector,
) -> None:
    """Add a problem if the unit of a parameter's value does not fit the parameter.

    `value_name` names one value of the source, or is None for a source with one value.
    The unit fits if it can be converted to the unit that the strategy expects for the
    parameter. For the identity strategy, which does not convert, it must be the unit that
    the data need kind gives for the parameter.
    """
    source_value = source.get_value(value_name)
    unit = source_value.unit
    what = source.name if value_name is None else value_name
    # The identity strategy does not convert, so the unit must be the one of the kind
    if strategy.name == strategies.IDENTITY:
        target = need_kind.units.get(parameter)
        if target is not None and unit != target:
            message = (
                f"source '{source.name}' gives '{what}' in {unit}, but data need "
                f"'{need_name}' uses identity, which does not convert units, so it "
                f"must be given in {target}"
            )
            problems.add(display_path, source_value.line, message)
    # For every other strategy, the unit must convert to the unit the strategy expects
    else:
        target = strategy.units.get(parameter)
        if target is not None and not strategies.can_convert(unit, target):
            message = (
                f"source '{source.name}' gives '{what}' in {unit}, but compute strategy "
                f"'{strategy.name}' expects {target} for parameter '{parameter}'"
            )
            problems.add(display_path, source_value.line, message)
