"""JSON Schemas for the YAML inputs files, so an editor suggests and checks what is typed.

There is one schema for each scope: `arm.schema.json`, `location.schema.json` and
`global.schema.json`, in `0100_data_prep/schema/`. An inputs file names its schema in its
first line, which `get_schema_line` gives:

    # yaml-language-server: $schema=../../schema/arm.schema.json

With that line, VS Code with the YAML extension suggests the names of the data needs and
of the groups, the fields, the compute strategy names and the units, and underlines what
the schema does not allow.

The schemas are only a help in the editor. Loading the inputs stays the real check: a
schema cannot check that a parameter names a source that exists, that a unit fits, that a
CSV file is complete, or that each decision field of a data need in a group is on the
data need or on the group.

The schemas are generated, and the generated files are committed. Do not edit them. After
a change to the data need kinds, the fields of a data need, of a group or of a source, the
settings of a microdata survey, the units, the compute strategies or the arm list, write
them again:

    make schemas

A test fails while a committed schema differs from what this module writes.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from loguru import logger

from lsff_utils import paths
from lsff_utils.data_prep import arms, layout
from lsff_utils.data_prep.compute import strategies
from lsff_utils.data_prep.compute.strategies import StrategyRegistry
from lsff_utils.data_prep.inputs import fields, input_data_need
from lsff_utils.data_prep.layout import Scope

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Any, Sequence, TypeAlias

    from lsff_utils.data_prep.arms import Arm
    from lsff_utils.data_prep.inputs.fields import Field
    from lsff_utils.data_prep.inputs.input_data_need import DataNeedKind

JsonSchema: TypeAlias = "dict[str, Any]"
"""A JSON Schema, or a part of one."""

_SCHEMA_DIR_NAME = "schema"

SCHEMA_DIR = paths.REPO_ROOT / "0100_data_prep" / _SCHEMA_DIR_NAME
"""The directory that holds the committed schemas."""

_DRAFT = "http://json-schema.org/draft-07/schema#"
_NON_GROUP_DATA_NEED = "data_need"
_SOURCE = "source"
_NAMED_VALUE = "named_value"
_GROUP_DATA_NEED = "group_data_need"
_LOOKUP_SOURCE = "{name}_source"
_LOOKUP_VALUE = "{name}_value"

_GROUP_DESCRIPTIONS = {
    "reason": "The default reason of the data needs of the group.",
    "decider": "The default decider of the data needs of the group.",
    "date_of_decision": "The default date of decision of the data needs of the group.",
    "sources": (
        "The sources that every data need of the group can use. Give each source a name "
        "of your choice."
    ),
    "data_needs": (
        "The data needs of the group. Each one has its own compute strategy and "
        "parameters."
    ),
}
"""The description of each field of a group that the editor shows."""

_GROUP_NEED_DESCRIPTIONS = {
    "reason": (
        "Why these sources and this compute strategy were chosen. Leave it out to use "
        "the reason of the group."
    ),
    "decider": "Who made the decision. Leave it out to use the decider of the group.",
    "date_of_decision": (
        "The date of the decision, such as 2026-10-01. Leave it out to use the date of "
        "the group."
    ),
    "compute_strategy": "The compute strategy that turns the sources into the values.",
    "parameters": (
        "The source of the group that each parameter of the compute strategy takes its "
        "value from: a source name such as nfcms_2021, or a source name and a value name "
        "such as nfcms_2021.mean."
    ),
}
"""The description of each field of a data need in a group that the editor shows."""

_NON_GROUP_NEED_DESCRIPTIONS = {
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
"""The description of each field of a data need that is not in a group that the editor
shows."""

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

_GATES_FOUNDATION_VALUE_DESCRIPTIONS = {
    "units": "The unit of the values in the extract.",
    "metric": "The metric to select, such as coverage or g_per_capita.",
    "year": "The year to select, such as 2035. Leave it out for current.",
    "wealth_quintile": (
        "The wealth quintile to select, such as total for the national value. Leave it out "
        "to get quintiles 1 to 5."
    ),
    "source_sheet": (
        "The workbook sheet to select, such as Burden x Vehicle Matrix. Give it when two "
        "sheets both have a value for the lookup."
    ),
}
"""The description of each filter and field of a `gates_foundation` value that the editor
shows."""

_MICRODATA_VALUE_DESCRIPTIONS = {
    "units": "The unit of the values in the extract.",
    "metric": "The metric to select, such as hemoglobin_mean_disparities.",
    "sex": "The sex to select: female or male. Leave it out to keep sex as a dimension.",
    "age_start": (
        "The start of the age group to select, such as 15. Leave it out to keep ages as a "
        "dimension."
    ),
    "age_end": (
        "The end of the age group to select, such as 125. Leave it out to keep ages as a "
        "dimension."
    ),
    "pregnant": (
        "The pregnancy status to select: pregnant or not_pregnant. Give it when the rows "
        "have both."
    ),
    "wealth_quintile": (
        "The wealth quintile to select, such as 3. Leave it out to get quintiles 1 to 5."
    ),
}
"""The description of each filter and field of a `dhs` or `hces` value that the editor
shows."""

_LOOKUP_VALUE_DESCRIPTIONS = {
    "gates_foundation": _GATES_FOUNDATION_VALUE_DESCRIPTIONS,
    "dhs": _MICRODATA_VALUE_DESCRIPTIONS,
    "hces": _MICRODATA_VALUE_DESCRIPTIONS,
}
"""The descriptions of the fields of a value of each lookup source, by source name."""

_MICRODATA_SETTING_DESCRIPTIONS = {
    "round": "The years of the survey round, such as 2016 or 2023-2024.",
    "directory": "The directory that holds the survey files.",
    "women": "The file of the women's survey, in the directory.",
    "births": "The file of the births, in the directory.",
    "household_members": "The file of the household members, in the directory.",
    "households": (
        "The file of the households, in the directory. Give it when maternal_mortality is "
        "household_deaths."
    ),
    "maternal_mortality": (
        "The method for maternal mortality: household_deaths uses the deaths that "
        "households report, and siblings uses the deaths of sisters that women report. "
        "Leave it out to extract no maternal mortality."
    ),
    "level_files": (
        "The file of each level of the survey, in the directory, by level number, such as 1."
    ),
}
"""The description of each setting of a microdata survey that the editor shows."""


def build_schemas(
    kinds: Sequence[DataNeedKind],
    arms: Sequence[Arm],
    strategy_names: Sequence[str],
) -> dict[Scope, JsonSchema]:
    """Return the JSON Schema of the inputs files of each scope.

    Each schema is a JSON Schema of draft-07 that describes one inputs file:

    - The file is a mapping of name to data need or to group. It allows only the names
      of the schema's scope, and requires none of them, because which data needs a file
      must hold depends on its arms. A name comes from a kind of that scope, with
      `{fortificant}` and `{vehicle}` filled in from each arm, as
      `DataNeedKind.get_names_for_arm` does. For a kind in a group, such as `share` of
      `consumption`, the name is the group's name, `consumption`. Each data need
      has a description that gives the unit of its kind.
    - A group has exactly the fields of `fields.GROUP_FIELDS`, with their types.
      `data_needs` allows only the short names of the group's data needs, such as
      `share`, and must hold at least one.
    - A data need in a group has exactly the fields of `fields.GROUP_NEED_FIELDS`, with
      their types, so it has no `sources`. The schema does not check that each decision
      field is on the data need or on the group. Loading the inputs checks that.
    - A data need that is not in a group has exactly the fields of
      `fields.NON_GROUP_NEED_FIELDS`, all required, with their types. `compute_strategy`
      is one of `strategy_names`. `parameters` maps each parameter name to a string.
      `sources` maps each source name to a source.
    - A source has the fields of `fields.SOURCE_FIELDS`, with their types, and requires
      `citation`. It gives exactly one of `value`, `values` and `file`. A source with
      `value` or `file` requires `units`, which is one of `strategies.KNOWN_UNITS`. A
      source with `values` has no `units` of its own, and `values` holds at least one
      named value.
    - A named value has exactly the fields of `fields.NAMED_VALUE_FIELDS`, with their
      types. It requires `units`, which is one of `strategies.KNOWN_UNITS`, and gives
      exactly one of `value` and `file`.
    - A source named in `fields.LOOKUP_SOURCES` is a lookup source instead. It has the
      fields of `fields.LOOKUP_SOURCE_FIELDS` and requires `values`, which holds at least
      one lookup value. Its `citation` is optional. A lookup value has the fields that
      `fields.LOOKUP_VALUE_FIELDS` gives for its source, and requires `metric` and
      `units`, which is one of `strategies.KNOWN_UNITS`. The global file allows no lookup
      source, and only the arm file allows one of `fields.ARM_ONLY_LOOKUP_SOURCES`.

    The location schema also has the property `microdata`, a mapping of survey name to
    settings. It allows only the surveys of `fields.MICRODATA_SURVEY_FIELDS`, each with
    exactly its fields and their types. A `dhs` survey whose `maternal_mortality` is
    `household_deaths` requires `households`. The schema does not check that the keys of
    `level_files` are integers or that the required levels are there. Loading the inputs
    checks both.

    The result does not depend on the order of `kinds`, of `arms` or of `strategy_names`.

    Parameters
    ----------
    kinds
        The data need kinds, such as `input_data_need.DATA_NEED_KINDS`.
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

    Raises
    ------
    ValueError
        If the kinds do not fit together, as `input_data_need.check_kinds` describes.
    """
    input_data_need.check_kinds(kinds)
    schemas = {}
    for scope in Scope:
        # Arms share the location file and the global file, so each scope gets the names
        # of every arm
        properties: dict[str, JsonSchema] = {}
        # The kind of each data need in a group, by group name and then by short name
        kind_by_short_name_by_group: dict[str, dict[str, DataNeedKind]] = {}
        for need_kind in kinds:
            if need_kind.scope != scope:
                continue
            for arm in arms:
                for group_name, short_name in need_kind.get_names_for_arm(arm):
                    if group_name is None:
                        properties[short_name] = _build_described_reference(
                            need_kind, _NON_GROUP_DATA_NEED
                        )
                    elif group_name not in kind_by_short_name_by_group:
                        kind_by_short_name_by_group[group_name] = {short_name: need_kind}
                    else:
                        kind_by_short_name_by_group[group_name][short_name] = need_kind
        # A group is a top-level property, and the full names of its data needs are not
        for group_name, kind_by_short_name in kind_by_short_name_by_group.items():
            properties[group_name] = _build_group_schema(
                group_name, kind_by_short_name, scope
            )
        if scope == Scope.LOCATION:
            properties[fields.MICRODATA_KEY] = _build_microdata_schema()
        schemas[scope] = {
            "$schema": _DRAFT,
            "title": f"LSFF inputs file of the {scope} scope",
            "type": "object",
            "additionalProperties": False,
            "properties": {name: properties[name] for name in sorted(properties)},
            "definitions": {
                _NON_GROUP_DATA_NEED: _build_need_schema(
                    strategy_names, scope, in_group=False
                ),
                _GROUP_DATA_NEED: _build_need_schema(strategy_names, scope, in_group=True),
                _SOURCE: _build_source_schema(),
                _NAMED_VALUE: _build_named_value_schema(),
                **_build_lookup_definitions(),
            },
        }
    return schemas


def _build_described_reference(need_kind: DataNeedKind, definition: str) -> JsonSchema:
    """Return a schema that refers to a definition and describes the value of a kind.

    A `$ref` of draft-07 ignores the keywords next to it, so `allOf` holds the reference
    and the description stays in effect.
    """
    return {
        "description": f"Value in {need_kind.unit}.",
        "allOf": [{"$ref": _get_reference(definition)}],
    }


def _build_group_schema(
    group_name: str, kind_by_short_name: dict[str, DataNeedKind], scope: Scope
) -> JsonSchema:
    """Return the schema of one group of a scope: its fields, its sources and its data
    needs.

    `kind_by_short_name` is the kind of each data need of the group, by short name, such
    as `share`. `data_needs` allows only these short names, requires none of them, and
    must hold at least one. The result does not depend on the order of the short names.
    """
    short_names = sorted(kind_by_short_name)
    full_names = ", ".join(f"{group_name}.{short_name}" for short_name in short_names)
    properties = _build_properties(fields.GROUP_FIELDS, _GROUP_DESCRIPTIONS)
    _add_source_rules(properties["sources"], scope)
    properties["data_needs"]["additionalProperties"] = False
    properties["data_needs"]["minProperties"] = 1
    properties["data_needs"]["properties"] = {
        short_name: _build_described_reference(
            kind_by_short_name[short_name], _GROUP_DATA_NEED
        )
        for short_name in short_names
    }
    description = f"A group of data needs that share one set of sources: {full_names}."
    return {
        "description": description,
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": fields.list_required_fields(fields.GROUP_FIELDS),
    }


def _get_reference(definition: str) -> str:
    """Return the JSON pointer of a definition of the schema, for a `$ref`."""
    return f"#/definitions/{definition}"


def _build_need_schema(
    strategy_names: Sequence[str], scope: Scope, in_group: bool
) -> JsonSchema:
    """Return the schema of one data need of a scope, in a group or not.

    A data need that is not in a group requires all of its fields. A data need in a
    group has no `sources`, and the schema does not require its decision fields, because
    the group can give them.
    """
    if in_group:
        allowed_fields = fields.GROUP_NEED_FIELDS
        descriptions = _GROUP_NEED_DESCRIPTIONS
    else:
        allowed_fields = fields.NON_GROUP_NEED_FIELDS
        descriptions = _NON_GROUP_NEED_DESCRIPTIONS
    properties = _build_properties(allowed_fields, descriptions)
    properties["compute_strategy"]["enum"] = sorted(strategy_names)
    if not in_group:
        _add_source_rules(properties["sources"], scope)
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": fields.list_required_fields(allowed_fields),
    }


def _add_source_rules(sources: JsonSchema, scope: Scope) -> None:
    """Add the rule of each source to the schema of a `sources` field of a scope.

    A lookup source takes its location from its file, so the global file allows none. A
    lookup source in `fields.ARM_ONLY_LOOKUP_SOURCES` also takes its vehicle from its
    file, so only the arm file allows it.
    """
    properties: JsonSchema = {}
    for name in fields.LOOKUP_SOURCES:
        is_allowed = (
            scope == Scope.ARM
            if name in fields.ARM_ONLY_LOOKUP_SOURCES
            else scope != Scope.GLOBAL
        )
        properties[name] = (
            {"$ref": _get_reference(_LOOKUP_SOURCE.format(name=name))}
            if is_allowed
            else False
        )
    sources["properties"] = properties
    sources["additionalProperties"] = {"$ref": _get_reference(_SOURCE)}


def _build_source_schema() -> JsonSchema:
    """Return the schema of one source, with the rules of `fields.check_source`."""
    properties = _build_properties(fields.SOURCE_FIELDS, _SOURCE_DESCRIPTIONS)
    properties["units"]["enum"] = sorted(strategies.KNOWN_UNITS)
    properties["values"]["minProperties"] = 1
    properties["values"]["additionalProperties"] = {"$ref": _get_reference(_NAMED_VALUE)}

    # One alternative for each kind. Each alternative forbids the other kinds, so a
    # source matches at most one of them.
    alternatives = []
    for kind in fields.SOURCE_KINDS:
        required = [kind]
        forbidden = [other for other in fields.SOURCE_KINDS if other != kind]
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
        "required": fields.list_required_fields(fields.SOURCE_FIELDS),
        "oneOf": alternatives,
    }


def _build_named_value_schema() -> JsonSchema:
    """Return the schema of one entry under `values`, with the rules of the loader."""
    properties = _build_properties(fields.NAMED_VALUE_FIELDS, _NAMED_VALUE_DESCRIPTIONS)
    properties["units"]["enum"] = sorted(strategies.KNOWN_UNITS)
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": fields.list_required_fields(fields.NAMED_VALUE_FIELDS),
        # `oneOf` of the two kinds means exactly one: both kinds together match twice
        "oneOf": [{"required": [kind]} for kind in fields.VALUE_KINDS],
    }


def _build_lookup_definitions() -> dict[str, JsonSchema]:
    """Return the schema of each lookup source and of its values, by definition name."""
    definitions = {}
    for name in fields.LOOKUP_SOURCES:
        definitions[_LOOKUP_SOURCE.format(name=name)] = _build_lookup_source_schema(name)
        definitions[_LOOKUP_VALUE.format(name=name)] = _build_lookup_value_schema(name)
    return definitions


def _build_lookup_source_schema(name: str) -> JsonSchema:
    """Return the schema of a lookup source, which looks its values up in an extract."""
    properties = _build_properties(fields.LOOKUP_SOURCE_FIELDS, _LOOKUP_SOURCE_DESCRIPTIONS)
    properties["values"]["minProperties"] = 1
    properties["values"]["additionalProperties"] = {
        "$ref": _get_reference(_LOOKUP_VALUE.format(name=name))
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": fields.list_required_fields(fields.LOOKUP_SOURCE_FIELDS),
    }


def _build_lookup_value_schema(name: str) -> JsonSchema:
    """Return the schema of one entry under the `values` of a lookup source."""
    value_fields = fields.LOOKUP_VALUE_FIELDS[name]
    properties = _build_properties(value_fields, _LOOKUP_VALUE_DESCRIPTIONS[name])
    properties["units"]["enum"] = sorted(strategies.KNOWN_UNITS)
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": fields.list_required_fields(value_fields),
    }


def _build_microdata_schema() -> JsonSchema:
    """Return the schema of the `microdata` section, with the rules of
    `validation.check_microdata`."""
    surveys: dict[str, JsonSchema] = {}
    for survey, survey_fields in fields.MICRODATA_SURVEY_FIELDS.items():
        surveys[survey] = {
            "type": "object",
            "additionalProperties": False,
            "properties": _build_properties(survey_fields, _MICRODATA_SETTING_DESCRIPTIONS),
            "required": fields.list_required_fields(survey_fields),
        }
    # `if` requires the method, because `properties` alone also matches a survey without it
    surveys["dhs"]["if"] = {
        "properties": {"maternal_mortality": {"const": fields.HOUSEHOLD_DEATHS}},
        "required": ["maternal_mortality"],
    }
    surveys["dhs"]["then"] = {"required": ["households"]}
    return {
        "description": (
            "The survey microdata to extract for the location, by survey name. It is not a "
            "data need. By convention, put it at the top of the file."
        ),
        "type": "object",
        "additionalProperties": False,
        "properties": surveys,
    }


def _build_properties(
    allowed_fields: dict[str, Field], descriptions: dict[str, str]
) -> dict[str, JsonSchema]:
    """Return the schema of each field: the JSON Schema of its kind, and its description.

    Each schema is a new dict, so the caller can add rules to it.
    """
    properties = {}
    for name, field in allowed_fields.items():
        properties[name] = dict(field.json_schema)
        if name in descriptions:
            properties[name]["description"] = descriptions[name]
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

    The schemas come from `build_schemas` with `input_data_need.DATA_NEED_KINDS`, every arm of
    `arms.get_configured_arms` and every strategy of the `StrategyRegistry`. Each one is
    written to `schema_dir` under the name that `get_schema_file` gives, as JSON with
    sorted keys, an indent of two spaces and a final newline, so the same inputs always
    give the same text. `schema_dir` is created if it does not exist.

    Returns
    -------
        The path of each file written, in the order of the scopes.
    """
    schemas = build_schemas(
        kinds=input_data_need.DATA_NEED_KINDS,
        arms=arms.get_configured_arms(),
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
