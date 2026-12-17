"""JSON Schemas for the YAML inputs files, so an editor suggests and checks what is typed.

There is one schema for each scope: `arm.schema.json`, `location.schema.json` and
`global.schema.json`, in `0100_data_prep/schema/`. An inputs file names its schema in its
first line, which `get_schema_line` gives:

    # yaml-language-server: $schema=../../schema/arm.schema.json

With that line, VS Code with the YAML extension suggests the data need names, the fields,
the compute strategy names and the units, and underlines what the schema does not allow.

The schemas are only a help in the editor. Loading the inputs stays the real check: a
schema cannot check that a parameter names a source that exists, that a unit fits, or that
a CSV file is complete.

The schemas are generated, and the generated files are committed. Do not edit them. After
a change to the data need kinds, the fields of a data need or of a source, the units, the
compute strategies or the arm list, write them again:

    make schemas

A test fails while a committed schema differs from what this module writes.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from loguru import logger

from lsff_utils import paths
from lsff_utils.data_prep import strategies
from lsff_utils.data_prep.inputs import data_need, fields, layout, loader, parser
from lsff_utils.data_prep.inputs.layout import Scope
from lsff_utils.data_prep.strategies import StrategyRegistry

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Any, Sequence, TypeAlias

    from lsff_utils.data_prep.inputs.arms import Arm
    from lsff_utils.data_prep.inputs.data_need import DataNeedKind
    from lsff_utils.data_prep.inputs.fields import FieldType

JsonSchema: TypeAlias = "dict[str, Any]"
"""A JSON Schema, or a part of one."""

_SCHEMA_DIR_NAME = "schema"

SCHEMA_DIR = paths.REPO_ROOT / "0100_data_prep" / _SCHEMA_DIR_NAME
"""The directory that holds the committed schemas."""

_DRAFT = "http://json-schema.org/draft-07/schema#"
_DATA_NEED = "data_need"
_SOURCE = "source"
_NAMED_VALUE = "named_value"
_LOOKUP_SOURCE = "lookup_source"
_LOOKUP_VALUE = "lookup_value"

_NEED_DESCRIPTIONS = {
    "reason": "Why these sources and this compute strategy were chosen.",
    "decider": "Who made the decision.",
    "date_of_decision": "The date of the decision, such as 2026-10-01.",
    "compute_strategy": "The compute strategy that turns the sources into the values.",
    "parameters": (
        "The source that each parameter of the compute strategy takes its value from: a "
        "source name such as nfcms_2021, or a source name and a value name such as "
        "nfcms_2021.mean."
    ),
    "sources": "The sources of the data need. Give each source a name of your choice.",
}
"""The description of each field of a data need that the editor shows."""

_SOURCE_DESCRIPTIONS = {
    "citation": "Where the data come from.",
    "year": "The year of the data.",
    "units": (
        "The unit of 'value' or of 'file'. Leave it out with 'values': each named value "
        "has its own units."
    ),
    "value": "One number. Give exactly one of value, values and file.",
    "values": (
        "Named values, such as mean and sd. Each one has its own units, and a value or a "
        "file. Give exactly one of value, values and file."
    ),
    "file": (
        "A CSV file that holds a table, relative to the data directory. Give exactly one "
        "of value, values and file."
    ),
}
"""The description of each field of a source that the editor shows."""

_NAMED_VALUE_DESCRIPTIONS = {
    "value": "One number. Give either value or file.",
    "file": (
        "A CSV file that holds a table, relative to the data directory. Give either value "
        "or file."
    ),
    "units": "The unit of the value or of the file.",
}
"""The description of each field of a named value that the editor shows."""

_LOOKUP_SOURCE_DESCRIPTIONS = {
    "citation": "Where the data come from. Optional: the extract records each value's cell.",
    "values": (
        "Named values, such as share and mean. Each one has its own units and the extract "
        "columns that select its rows."
    ),
}
"""The description of each field of a lookup source that the editor shows."""

_LOOKUP_VALUE_DESCRIPTIONS = {
    "units": "The unit of the values in the extract.",
    "metric": "The metric to select, such as coverage or g_per_capita.",
    "year": "The year to select, such as 2035. Leave it out for current.",
    "sex": "The sex to select. Leave it out to keep each sex as a dimension.",
    "age_start": "The start of the age group to select.",
    "age_end": "The end of the age group to select.",
    "pregnant": "Whether to select the values for pregnant women.",
    "wealth_quintile": (
        "The wealth quintile to select, such as total for the national value. Leave it out "
        "to get quintiles 1 to 5."
    ),
}
"""The description of each filter and field of a lookup value that the editor shows."""


def build_schemas(
    kinds: Sequence[DataNeedKind], arms: Sequence[Arm], strategy_names: Sequence[str]
) -> dict[Scope, JsonSchema]:
    """Return the JSON Schema of the inputs files of each scope.

    Each schema is a JSON Schema of draft-07 that describes one inputs file:

    - The file is a mapping of data need name to data need. It allows only the names of
      the schema's scope, and requires none of them, because which data needs a file must
      hold depends on its arms. A name comes from a kind of that scope, with
      `{fortificant}` and `{vehicle}` filled in from each arm, as
      `parser.get_names_for_arm` does. Each name has a description that gives the value
      names and units of its kind.
    - A data need has exactly the fields of `fields.NEED_TYPES`, all required, with
      their types. `compute_strategy` is one of `strategy_names`. `parameters` maps each
      parameter name to a string. `sources` maps each source name to a source.
    - A source has the fields of `fields.SOURCE_TYPES`, with their types, and requires
      `citation`. It gives exactly one of `value`, `values` and `file`. The kinds in
      `fields.UNSUPPORTED_KINDS` are not allowed. A source with `value` or `file`
      requires `units`, which is one of `strategies.KNOWN_UNITS`. A source with `values`
      has no `units` of its own, and `values` holds at least one named value.
    - A named value has exactly the fields of `fields.NAMED_VALUE_TYPES`, with their
      types. It requires `units`, which is one of `strategies.KNOWN_UNITS`, and gives
      exactly one of `value` and `file`.
    - A source named in `fields.LOOKUP_SOURCES` is a lookup source instead. It has the
      fields of `fields.LOOKUP_SOURCE_TYPES` and requires `values`, which holds at least
      one lookup value. Its `citation` is optional. A lookup value has the fields of
      `fields.LOOKUP_VALUE_TYPES`, and requires `metric` and `units`, which is one of
      `strategies.KNOWN_UNITS`. The global file allows no lookup source.

    The result does not depend on the order of `arms` or of `strategy_names`.

    Parameters
    ----------
    kinds
        The data need kinds, such as `data_need.DATA_NEED_KINDS`.
    arms
        The arms whose fortificants and vehicles fill in the data need names. Arms that
        are not active count too, because their files may exist.
    strategy_names
        The name of every compute strategy, as `StrategyRegistry.get_strategy_names`
        returns.

    Returns
    -------
        The schema of each scope. Every scope is a key. The schema of a scope that no kind
        has allows no data needs.
    """
    schemas = {}
    for scope in Scope:
        # Arms share the location file and the global file, so each scope gets the names
        # of every arm
        kind_by_name = {
            name: need_kind
            for need_kind in kinds
            if need_kind.scope == scope
            for arm in arms
            for name in parser.get_names_for_arm(need_kind, arm)
        }
        schemas[scope] = {
            "$schema": _DRAFT,
            "title": f"LSFF inputs file of the {scope} scope",
            "type": "object",
            "additionalProperties": False,
            "properties": {
                # A `$ref` of draft-07 ignores the keywords next to it, so `allOf` holds
                # the reference and the description stays in effect
                name: {
                    "description": _describe_values(kind_by_name[name]),
                    "allOf": [{"$ref": _get_reference(_DATA_NEED)}],
                }
                for name in sorted(kind_by_name)
            },
            "definitions": {
                _DATA_NEED: _build_need_schema(strategy_names, scope),
                _SOURCE: _build_source_schema(),
                _NAMED_VALUE: _build_named_value_schema(),
                _LOOKUP_SOURCE: _build_lookup_source_schema(),
                _LOOKUP_VALUE: _build_lookup_value_schema(),
            },
        }
    return schemas


def _describe_values(need_kind: DataNeedKind) -> str:
    """Return the value names and units of a kind in words, for the editor to show."""
    values = ", ".join(f"{name} in {unit}" for name, unit in need_kind.units.items())
    return f"Values: {values}."


def _get_reference(definition: str) -> str:
    """Return the JSON pointer of a definition of the schema, for a `$ref`."""
    return f"#/definitions/{definition}"


def _build_need_schema(strategy_names: Sequence[str], scope: Scope) -> JsonSchema:
    """Return the schema of one data need: all fields required, and no other allowed.

    A lookup source takes its location from its file, so the global file allows none.
    """
    properties = _build_properties(fields.NEED_TYPES, _NEED_DESCRIPTIONS)
    properties["compute_strategy"]["enum"] = sorted(strategy_names)
    lookup_source = (
        {"$ref": _get_reference(_LOOKUP_SOURCE)} if scope != Scope.GLOBAL else False
    )
    properties["sources"]["properties"] = {
        name: lookup_source for name in fields.LOOKUP_SOURCES
    }
    properties["sources"]["additionalProperties"] = {"$ref": _get_reference(_SOURCE)}
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": list(fields.NEED_TYPES),
    }


def _build_source_schema() -> JsonSchema:
    """Return the schema of one source, with the rules of `fields.check_source`."""
    supported_kinds = [
        kind for kind in fields.SOURCE_KINDS if kind not in fields.UNSUPPORTED_KINDS
    ]
    # Leaving out the unsupported kinds makes them unknown fields, which are not allowed
    field_types = {
        field: field_type
        for field, field_type in fields.SOURCE_TYPES.items()
        if field not in fields.UNSUPPORTED_KINDS
    }
    properties = _build_properties(field_types, _SOURCE_DESCRIPTIONS)
    properties["units"]["enum"] = sorted(strategies.KNOWN_UNITS)
    properties["values"]["minProperties"] = 1
    properties["values"]["additionalProperties"] = {"$ref": _get_reference(_NAMED_VALUE)}

    # One alternative for each supported kind. Each alternative forbids the other kinds,
    # so a source matches at most one of them.
    alternatives = []
    for kind in supported_kinds:
        required = [kind]
        forbidden = [other for other in supported_kinds if other != kind]
        # A number or a file must have a unit. The units of named values go under each
        # value, not on the source.
        if kind in fields.VALUE_KINDS:
            required.append("units")
        else:
            forbidden.append("units")
        alternatives.append(
            {
                "required": required,
                "not": {"anyOf": [{"required": [field]} for field in forbidden]},
            }
        )
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": ["citation"],
        "oneOf": alternatives,
    }


def _build_named_value_schema() -> JsonSchema:
    """Return the schema of one entry under `values`, with the rules of the loader."""
    properties = _build_properties(fields.NAMED_VALUE_TYPES, _NAMED_VALUE_DESCRIPTIONS)
    properties["units"]["enum"] = sorted(strategies.KNOWN_UNITS)
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": ["units"],
        # `oneOf` of the two kinds means exactly one: both kinds together match twice
        "oneOf": [{"required": [kind]} for kind in fields.VALUE_KINDS],
    }


def _build_lookup_source_schema() -> JsonSchema:
    """Return the schema of a source that looks its values up in an extract."""
    properties = _build_properties(fields.LOOKUP_SOURCE_TYPES, _LOOKUP_SOURCE_DESCRIPTIONS)
    properties["values"]["minProperties"] = 1
    properties["values"]["additionalProperties"] = {"$ref": _get_reference(_LOOKUP_VALUE)}
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": ["values"],
    }


def _build_lookup_value_schema() -> JsonSchema:
    """Return the schema of one entry under the `values` of a lookup source."""
    properties = _build_properties(fields.LOOKUP_VALUE_TYPES, _LOOKUP_VALUE_DESCRIPTIONS)
    properties["units"]["enum"] = sorted(strategies.KNOWN_UNITS)
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": ["metric", "units"],
    }


def _build_properties(
    field_types: dict[str, FieldType], descriptions: dict[str, str]
) -> dict[str, JsonSchema]:
    """Return the schema of each field: its type from the table, and its description.

    Each schema is a new dict, so the caller can add rules to it.
    """
    properties = {}
    for field, field_type in field_types.items():
        properties[field] = dict(field_type.json_schema)
        if field in descriptions:
            properties[field]["description"] = descriptions[field]
    return properties


def get_schema_file(scope: Scope) -> str:
    """Return the file name of a scope's schema, such as `arm.schema.json`."""
    return f"{scope}.schema.json"


def get_schema_line(scope: Scope) -> str:
    """Return the first line of an inputs file of a scope, which names its schema.

    The line is a comment that the YAML extension reads. The path in it is relative to
    the inputs file, for an inputs directory that sits next to the schema directory. An
    arm file and a location file are one directory below the inputs directory, and the
    global file is in it:

    - arm: `# yaml-language-server: $schema=../../schema/arm.schema.json`
    - location: `# yaml-language-server: $schema=../../schema/location.schema.json`
    - global: `# yaml-language-server: $schema=../schema/global.schema.json`

    The line has no line ending.
    """
    # One step up leaves the inputs directory, and one more for each directory of the
    # file's path below it
    steps_up = layout.FILE_TEMPLATES[scope].count("/") + 1
    path = "../" * steps_up + f"{_SCHEMA_DIR_NAME}/{get_schema_file(scope)}"
    return f"# yaml-language-server: $schema={path}"


def write_schemas(schema_dir: Path) -> list[Path]:
    """Write the schema of each scope for the configured arms, and return the files.

    The schemas come from `build_schemas` with `data_need.DATA_NEED_KINDS`, every arm of
    `loader.get_configured_arms` and every strategy of the `StrategyRegistry`. Each one is
    written to `schema_dir` under the name that `get_schema_file` gives, as JSON with
    sorted keys, an indent of two spaces and a final newline, so the same inputs always
    give the same text. `schema_dir` is created if it does not exist.

    Returns
    -------
        The path of each file written, in the order of the scopes.
    """
    schemas = build_schemas(
        kinds=data_need.DATA_NEED_KINDS,
        arms=loader.get_configured_arms(),
        strategy_names=StrategyRegistry().get_strategy_names(),
    )
    schema_dir.mkdir(parents=True, exist_ok=True)
    schema_paths = []
    for scope, schema in schemas.items():
        schema_path = schema_dir / get_schema_file(scope)
        schema_path.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n")
        schema_paths.append(schema_path)
    return schema_paths


def main() -> None:
    """Write the schemas to `SCHEMA_DIR` and log the path of each file written."""
    for schema_path in write_schemas(SCHEMA_DIR):
        logger.info(f"Wrote {schema_path}")


if __name__ == "__main__":
    main()
