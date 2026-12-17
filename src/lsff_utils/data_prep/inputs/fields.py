"""The fields of a data need, of a source and of a named value, and their types.

The checks in the validation module and the JSON Schemas in the schema module both read
these tables, so the loader and the editor apply the same rules.
"""

from __future__ import annotations

import dataclasses
import datetime
import math
from collections.abc import Mapping
from typing import TYPE_CHECKING

from lsff_utils.data_prep.extract.utilities import EXTRACT_COLUMNS

if TYPE_CHECKING:
    from typing import Any, Callable

    from lsff_utils.data_prep.inputs.schema import JsonSchema

SOURCE_KINDS = ("value", "values", "file", "lit", "hces", "dhs")
VALUE_KINDS = ("value", "file")
UNSUPPORTED_KINDS = ("lit", "hces", "dhs")

LOOKUP_SOURCES = ("gates_foundation",)
"""The source names that look their values up in an extract instead of giving them."""

LOOKUP_FILTERS = (
    *[column for column in EXTRACT_COLUMNS if column not in ("location", "vehicle", "value")],
    "year",
)
"""The extract columns a lookup may select rows by. The arm gives the location and vehicle."""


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


def is_mapping_of_mappings(value: Any) -> bool:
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
    json_schema: JsonSchema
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
        is_mapping_of_mappings, "a mapping of source name to mapping", _MAPPING_SCHEMA
    ),
}

SOURCE_TYPES: dict[str, FieldType] = {
    "citation": _STRING,
    "year": _NUMBER_OR_STRING,
    "units": _STRING,
    **{kind: _ANY for kind in SOURCE_KINDS},
    "value": _VALUE,
    "values": FieldType(
        is_mapping_of_mappings,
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

LOOKUP_SOURCE_TYPES: dict[str, FieldType] = {
    "citation": _STRING,
    "values": FieldType(
        is_mapping_of_mappings,
        "a mapping of value name to its filters and units",
        _MAPPING_SCHEMA,
    ),
}

LOOKUP_VALUE_TYPES: dict[str, FieldType] = {
    "units": _STRING,
    **{column: _NUMBER_OR_STRING for column in LOOKUP_FILTERS},
}
