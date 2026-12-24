"""The fields of a data need, a group, a source, a named value and a microdata survey.

Each `*_FIELDS` mapping gives the fields that one owner can have in the YAML, by field name.
A `Field` gives the kind of a field, which says which values it can have, and whether the
field is required.

The checks in the validation module and the JSON Schemas in the schema module both read
these mappings, so the loader and the editor apply the same rules.
"""

from __future__ import annotations

import dataclasses
import datetime
import math
from collections.abc import Mapping
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Any, Callable

    from lsff_utils.data_prep.inputs.schema import JsonSchema

SOURCE_KINDS = ("value", "values", "file")
VALUE_KINDS = ("value", "file")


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


def _is_level_file_mapping(value: Any) -> bool:
    """Whether a value is a mapping of int to string that has every level of
    `_REQUIRED_HCES_LEVELS`."""
    return (
        _is_string_mapping(value)
        and all(isinstance(level, int) for level in value)
        and all(level in value for level in _REQUIRED_HCES_LEVELS)
    )


def is_mapping_of_mappings(value: Any) -> bool:
    """Whether a value is a mapping whose values are all mappings."""
    return isinstance(value, Mapping) and all(
        isinstance(entry, Mapping) for entry in value.values()
    )


@dataclasses.dataclass(frozen=True)
class _FieldKind:
    """A kind of field, such as a string. Many fields can have one kind.

    It says which values a field of this kind can have.
    """

    matches: Callable[[Any], bool]
    """Whether a field of this kind can have a value."""
    description: str
    """The kind in words, for the problem message, such as `a string`."""
    json_schema: JsonSchema
    """The kind as a JSON Schema, for the schemas that editors read."""


_STRING_SCHEMA = {"type": "string"}
_MAPPING_SCHEMA = {"type": "object"}

_ANY = _FieldKind(_is_any_value, "any value", {})
_STRING = _FieldKind(_is_string, "a string", _STRING_SCHEMA)
_DATE_OR_STRING = _FieldKind(_is_date_or_string, "a date or a string", _STRING_SCHEMA)
_NUMBER_OR_STRING = _FieldKind(
    _is_number_or_string, "a number or a string", {"type": ["number", "string"]}
)
_NUMBER = _FieldKind(_is_finite_number, "a finite number", {"type": "number"})
_VALUE = _FieldKind(
    _is_finite_number,
    "a finite number; give a table in a CSV with 'file'",
    {"type": "number"},
)


@dataclasses.dataclass(frozen=True)
class Field:
    """One field of a data need, a group, a source or a named value, such as the `reason`
    of a group."""

    _kind: _FieldKind
    """The kind of field this is an example of. It says which values the field can have."""
    required: bool = True
    """Whether the owner of the field must have it."""

    def matches(self, value: Any) -> bool:
        """Return whether the field can have a value."""
        return self._kind.matches(value)

    @property
    def description(self) -> str:
        """The values that the field can have, in words, for the problem message, such as
        `a string`."""
        return self._kind.description

    @property
    def json_schema(self) -> JsonSchema:
        """The values that the field can have, as a JSON Schema, for the schemas that
        editors read. An editor reads a date as a string. For a mapping of mappings, this
        gives the type of the outer mapping only: the schema module adds the rules of its
        entries."""
        return self._kind.json_schema


def list_required_fields(allowed_fields: Mapping[str, Field]) -> list[str]:
    """Return the names of the fields that an owner must have in the YAML.

    `allowed_fields` is the fields that the owner can have, such as `GROUP_FIELDS`. The
    names are in its order.
    """
    return [name for name, field in allowed_fields.items() if field.required]


DECISION_FIELDS = ("reason", "decider", "date_of_decision")
"""The fields that record the decision behind a data need. Every data need must have each
one. A data need in a group can take each one from the group."""

_OPTIONAL_DECISION_FIELDS: dict[str, Field] = {
    "reason": Field(_STRING, required=False),
    "decider": Field(_STRING, required=False),
    "date_of_decision": Field(_DATE_OR_STRING, required=False),
}
"""The decision fields of a group and of a data need in a group, where each is optional."""

NON_GROUP_NEED_FIELDS: dict[str, Field] = {
    "reason": Field(_STRING),
    "decider": Field(_STRING),
    "date_of_decision": Field(_DATE_OR_STRING),
    "compute_strategy": Field(_STRING),
    "parameters": Field(
        _FieldKind(
            _is_string_mapping,
            "a mapping of parameter name to source name",
            {"type": "object", "additionalProperties": _STRING_SCHEMA},
        )
    ),
    "sources": Field(
        _FieldKind(
            is_mapping_of_mappings, "a mapping of source name to mapping", _MAPPING_SCHEMA
        )
    ),
}
"""The fields of a data need that is not in a group. Every field is required."""

GROUP_NEED_FIELDS: dict[str, Field] = {
    **_OPTIONAL_DECISION_FIELDS,
    "compute_strategy": NON_GROUP_NEED_FIELDS["compute_strategy"],
    "parameters": NON_GROUP_NEED_FIELDS["parameters"],
}
"""The fields of a data need in a group. It has no `sources`: it uses the sources of the
group. A decision field is optional here, but the data need or the group must give it.
The validation module checks that rule."""

GROUP_FIELDS: dict[str, Field] = {
    **_OPTIONAL_DECISION_FIELDS,
    "sources": NON_GROUP_NEED_FIELDS["sources"],
    "data_needs": Field(
        _FieldKind(
            is_mapping_of_mappings,
            "a mapping of data need name to mapping",
            _MAPPING_SCHEMA,
        )
    ),
}
"""The fields of a group. The decision fields are optional: they are the defaults of the
group's data needs."""

SOURCE_FIELDS: dict[str, Field] = {
    "citation": Field(_STRING),
    "year": Field(_NUMBER_OR_STRING, required=False),
    "units": Field(_STRING, required=False),
    **{kind: Field(_ANY, required=False) for kind in SOURCE_KINDS},
    "value": Field(_VALUE, required=False),
    "values": Field(
        _FieldKind(
            is_mapping_of_mappings,
            "a mapping of value name to its value and units",
            _MAPPING_SCHEMA,
        ),
        required=False,
    ),
    "file": Field(_STRING, required=False),
}
"""The fields of a source. A source must also have exactly one of `SOURCE_KINDS`. The
validation module checks that rule."""

NAMED_VALUE_FIELDS: dict[str, Field] = {
    "value": Field(_VALUE, required=False),
    "file": Field(_STRING, required=False),
    "units": Field(_STRING),
}
"""The fields of a named value. A named value must also have exactly one of `VALUE_KINDS`.
The validation module checks that rule."""

LOOKUP_SOURCE_FIELDS: dict[str, Field] = {
    "citation": Field(_STRING, required=False),
    "values": Field(
        _FieldKind(
            is_mapping_of_mappings,
            "a mapping of value name to its filters and units",
            _MAPPING_SCHEMA,
        )
    ),
}
"""The fields of a lookup source: a source whose name is one of `LOOKUP_SOURCES`."""

GATES_FOUNDATION_VALUE_FIELDS: dict[str, Field] = {
    "units": Field(_STRING),
    "metric": Field(_NUMBER_OR_STRING),
    "year": Field(_NUMBER_OR_STRING, required=False),
    "wealth_quintile": Field(_NUMBER_OR_STRING, required=False),
    "source_sheet": Field(_STRING, required=False),
}
"""The fields of a value of a `gates_foundation` source: its units, and the columns of the
GF snapshot that it may select rows by. The file gives the location and vehicle."""

HCES_VALUE_FIELDS: dict[str, Field] = {
    "units": Field(_STRING),
    "metric": Field(_STRING),
    "sex": Field(_STRING, required=False),
    "age_start": Field(_NUMBER, required=False),
    "age_end": Field(_NUMBER, required=False),
    "wealth_quintile": Field(_NUMBER_OR_STRING, required=False),
}
"""The fields of a value of an `hces` source: its units, and the columns of the HCES
extract that it may select rows by. The file gives the location and vehicle."""

DHS_VALUE_FIELDS: dict[str, Field] = {
    **HCES_VALUE_FIELDS,
    "pregnant": Field(_STRING, required=False),
}
"""The fields of a value of a `dhs` source: those of an `hces` value and `pregnant`, which
only the DHS extract has."""

LOOKUP_VALUE_FIELDS: dict[str, dict[str, Field]] = {
    "gates_foundation": GATES_FOUNDATION_VALUE_FIELDS,
    "dhs": DHS_VALUE_FIELDS,
    "hces": HCES_VALUE_FIELDS,
}
"""The fields of a value of each lookup source, by source name."""

LOOKUP_SOURCES = tuple(LOOKUP_VALUE_FIELDS)
"""The source names that look their values up in an extract instead of giving them."""

LOOKUP_FILTER_DEFAULTS: dict[str, dict[str, str]] = {"gates_foundation": {"year": "current"}}
"""The filters that a value of each lookup source has when it does not give them, by
source name."""

ARM_ONLY_LOOKUP_SOURCES = ("hces",)
"""The lookup sources whose values are per vehicle, so only an arm file may hold them."""

MICRODATA_KEY = "microdata"
"""The top-level key of a location file that holds the settings of the location's surveys.
It is not a data need, so it gives no output."""

HOUSEHOLD_DEATHS = "household_deaths"
"""The `maternal_mortality` method of a `dhs` survey that reads the `households` file."""

_MATERNAL_MORTALITY_METHODS = (HOUSEHOLD_DEATHS, "siblings")

_REQUIRED_HCES_LEVELS = (1, 2, 3, 5, 7, 11)
"""The levels of an `hces` survey that the HCES extractor reads."""

MICRODATA_SURVEY_FIELDS: dict[str, dict[str, Field]] = {
    "dhs": {
        "round": Field(_NUMBER_OR_STRING),
        "directory": Field(_STRING),
        "women": Field(_STRING),
        "births": Field(_STRING),
        "household_members": Field(_STRING),
        "households": Field(_STRING, required=False),
        "maternal_mortality": Field(
            _FieldKind(
                lambda value: value in _MATERNAL_MORTALITY_METHODS,
                " or ".join(_MATERNAL_MORTALITY_METHODS),
                {"type": "string", "enum": list(_MATERNAL_MORTALITY_METHODS)},
            ),
            required=False,
        ),
    },
    "hces": {
        "round": Field(_NUMBER_OR_STRING),
        "directory": Field(_STRING),
        "level_files": Field(
            _FieldKind(
                _is_level_file_mapping,
                "a mapping of level number to file name, with levels "
                f"{', '.join(str(level) for level in _REQUIRED_HCES_LEVELS[:-1])} and "
                f"{_REQUIRED_HCES_LEVELS[-1]}",
                {"type": "object", "additionalProperties": _STRING_SCHEMA},
            )
        ),
    },
}
"""The settings of each survey under `MICRODATA_KEY`, by survey name.

- `dhs` requires `round`, `directory`, `women`, `births` and `household_members`. It can
  also have `households` and `maternal_mortality`, which is `household_deaths` or
  `siblings`. The method `household_deaths` requires `households`. The validation module
  checks that rule.
- `hces` requires `round`, `directory` and `level_files`, a mapping of level number to file
  name. `level_files` must have levels 1, 2, 3, 5, 7 and 11, and can have others.

A `round` is a number or a string. Every other setting except `level_files` is a string."""
