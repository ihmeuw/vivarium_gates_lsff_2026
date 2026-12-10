"""Parse each inputs file: check its data needs and fields, and build its DataNeeds."""

import datetime
from collections import defaultdict
from collections.abc import Mapping
from typing import Any, Callable, Sequence

from lsff_utils.data_prep.inputs import data_need, layout, reader
from lsff_utils.data_prep.inputs.arms import Arm
from lsff_utils.data_prep.inputs.data_need import DataNeed, DataNeedKind, Source
from lsff_utils.data_prep.inputs.errors import InputError, Problem
from lsff_utils.data_prep.inputs.layout import Scope
from lsff_utils.data_prep.strategies import StrategyRegistry

SOURCE_KINDS = ("value", "values", "file", "gates_foundation", "lit", "hces", "dhs")
VALUE_KINDS = ("value", "file")
UNSUPPORTED_KINDS = ("gates_foundation", "lit", "hces", "dhs")


def is_number(value: Any) -> bool:
    """Whether a value is an int or a float, and not a bool."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_string(value: Any) -> bool:
    """Whether a value is a string."""
    return isinstance(value, str)


def _is_date_or_string(value: Any) -> bool:
    """Whether a value is a date or a string."""
    return isinstance(value, (str, datetime.date))


def _is_number_or_string(value: Any) -> bool:
    """Whether a value is a number or a string."""
    return isinstance(value, str) or is_number(value)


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


FieldTypes = dict[str, tuple[Callable[[Any], bool], str] | None]

_NEED_TYPES: FieldTypes = {
    "reason": (_is_string, "a string"),
    "decider": (_is_string, "a string"),
    "date_of_decision": (_is_date_or_string, "a date or a string"),
    "compute_strategy": (_is_string, "a string"),
    "parameters": (_is_string_mapping, "a mapping of parameter name to source name"),
    "sources": (_is_mapping_of_mappings, "a mapping of source name to mapping"),
}

_SOURCE_TYPES: FieldTypes = {
    "citation": (_is_string, "a string"),
    "year": (_is_number_or_string, "a number or a string"),
    "units": (_is_string, "a string"),
    **{kind: None for kind in SOURCE_KINDS},
    "values": (_is_mapping_of_mappings, "a mapping of value name to its value and units"),
    "file": (_is_string, "a string"),
}

_NAMED_VALUE_TYPES: FieldTypes = {
    "value": None,
    "file": (_is_string, "a string"),
    "units": (_is_string, "a string"),
}


def _check_fields(
    display_path: str,
    mapping: Mapping[Any, Any],
    line: int,
    owner: str,
    field_types: FieldTypes,
    required: tuple[str, ...],
) -> list[Problem]:
    """Unknown, wrongly typed and missing fields. `owner` is like "source 'nfcms'"."""
    problems = []
    for field, value in mapping.items():
        field_line = reader.get_key_line(mapping, field, line)
        if field not in field_types:
            message = f"unknown field '{field}' in {owner}"
            problems.append(Problem(display_path, field_line, message))
            continue
        field_type = field_types[field]
        if field_type is not None and not field_type[0](value):
            message = f"'{field}' of {owner} must be {field_type[1]}"
            problems.append(Problem(display_path, field_line, message))
    for field in required:
        if field not in mapping:
            problems.append(Problem(display_path, line, f"{owner} is missing '{field}'"))
    return problems


def check_source(source: Source, display_path: str) -> list[Problem]:
    """Field, type, kind and units problems of one source. Only used sources are checked."""
    owner = f"source '{source.name}'"
    problems = _check_fields(
        display_path, source.fields, source.line, owner, _SOURCE_TYPES, ("citation",)
    )
    kinds = [kind for kind in SOURCE_KINDS if kind in source.fields]
    if len(kinds) != 1:
        message = f"{owner} needs exactly one of {', '.join(SOURCE_KINDS)}"
        problems.append(Problem(display_path, source.line, message))
    elif kinds[0] in UNSUPPORTED_KINDS:
        message = f"'{kinds[0]}' sources are not supported yet"
        problems.append(Problem(display_path, source.line, message))
    elif kinds[0] in VALUE_KINDS and "units" not in source.fields:
        problems.append(Problem(display_path, source.line, f"{owner} is missing 'units'"))
    elif kinds[0] == "values":
        problems.extend(_check_named_values(source, display_path))
    return problems


def _check_named_values(source: Source, display_path: str) -> list[Problem]:
    """Problems with the entries under a source's `values`, which each need their units."""
    if "units" in source.fields:
        line = reader.get_key_line(source.fields, "units", source.line)
        message = f"'units' of source '{source.name}' goes under each of its values"
        return [Problem(display_path, line, message)]
    values = source.fields["values"]
    if not _is_mapping_of_mappings(values):
        return []
    problems = []
    for value_name, entry in values.items():
        line = reader.get_key_line(values, value_name, source.line)
        owner = f"value '{value_name}' of source '{source.name}'"
        problems.extend(
            _check_fields(display_path, entry, line, owner, _NAMED_VALUE_TYPES, ("units",))
        )
        if sum(kind in entry for kind in VALUE_KINDS) != 1:
            message = f"{owner} needs exactly one of {', '.join(VALUE_KINDS)}"
            problems.append(Problem(display_path, line, message))
    return problems


def _parse_need(
    display_path: str,
    name: str,
    need_kind: DataNeedKind,
    body: Any,
    line: int,
    registry: StrategyRegistry,
) -> tuple[DataNeed | None, list[Problem]]:
    """Check one data need's fields and build its DataNeed, or return its problems."""
    if not isinstance(body, Mapping):
        message = f"data need '{name}' must be a mapping of fields"
        return None, [Problem(display_path, line, message)]
    owner = f"data need '{name}'"
    problems = _check_fields(display_path, body, line, owner, _NEED_TYPES, tuple(_NEED_TYPES))
    if problems:
        return None, problems
    strategy_name = body["compute_strategy"]
    if not registry.has_strategy(strategy_name):
        strategy_line = reader.get_key_line(body, "compute_strategy", line)
        message = f"unknown compute strategy '{strategy_name}'"
        return None, [Problem(display_path, strategy_line, message)]
    raw_sources = body["sources"]
    sources = {
        str(source_name): Source(
            str(source_name),
            source_body,
            reader.get_key_line(raw_sources, source_name, line),
        )
        for source_name, source_body in raw_sources.items()
    }
    return DataNeed(name, need_kind, body, sources, display_path, line), []


def parse_file(
    display_path: str,
    contents: Any,
    need_kind_for_name: dict[str, DataNeedKind],
    requiring_arms: dict[str, list[Arm]],
    scope_for_name: dict[str, Scope],
    registry: StrategyRegistry,
) -> tuple[dict[str, DataNeed], list[Problem]]:
    """Check one file's data needs and fields, and build its `DataNeed`s.

    Three parameters are keyed by data need name. A name has its placeholders filled in,
    such as `iron_baseline_coverage`.

    Parameters
    ----------
    display_path
        The file's path relative to the inputs directory, such as `nigeria/wheat.yaml`.
    contents
        The file's loaded contents: its top-level mapping, or None for an empty or missing
        file.
    need_kind_for_name
        The kind of each data need name that this file may hold. A key of the file that
        is not a name here is reported as unknown or misplaced.
    requiring_arms
        The arms that require each data need name that this file must hold. A name here
        that is not a key of the file is reported as missing.
    scope_for_name
        The scope of each data need name that any file of the active arms may hold. A key
        of the file whose name has another scope is reported with the file it belongs in.
    registry
        Every compute strategy. A data need must name one of them.

    Returns
    -------
        The file's data needs that have no problems, by name, and every problem found.
    """
    if contents is None:
        contents = {}
    if not isinstance(contents, Mapping):
        message = f"{display_path} must be a mapping of data needs"
        return {}, [Problem(display_path, 1, message)]
    needs = {}
    problems = []
    for raw_name, body in contents.items():
        name = str(raw_name)
        line = reader.get_key_line(contents, raw_name, 1)
        if name not in need_kind_for_name:
            scope = scope_for_name.get(name)
            if scope is not None and scope != layout.get_scope(display_path):
                message = f"'{name}' belongs in {layout.describe_file(scope)}"
            else:
                message = f"unknown data need '{name}'"
            problems.append(Problem(display_path, line, message))
            continue
        need, need_problems = _parse_need(
            display_path, name, need_kind_for_name[name], body, line, registry
        )
        problems.extend(need_problems)
        if need is not None:
            needs[name] = need
    # Compare with the keys written in the file, not with the data needs that parsed, so
    # a data need with a bad field is reported once, for its field, and not also as missing
    written = {str(raw_name) for raw_name in contents}
    for name, arms in requiring_arms.items():
        if name not in written:
            arm_names = ", ".join(f"{arm.location} {arm.vehicle}" for arm in arms)
            message = f"missing data need '{name}', required for {arm_names}"
            problems.append(Problem(display_path, 1, message))
    return needs, problems


def _get_requiring_arms(
    active_arms: Sequence[Arm],
) -> defaultdict[str, defaultdict[str, list[Arm]]]:
    """Return the arms that require each data need, as `{path: {data need name: [arms]}}`.

    The path is the file that must hold the data need. Arms share `global.yaml` and their
    location file, so a data need in those files can have several arms.
    """
    requiring_arms: defaultdict[str, defaultdict[str, list[Arm]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for arm in active_arms:
        required_kinds = [
            need_kind for need_kind in data_need.DATA_NEED_KINDS if need_kind.required(arm)
        ]
        required_by_path = data_need.expand_kinds(required_kinds, [arm])
        for display_path, need_kind_for_name in required_by_path.items():
            for name in need_kind_for_name:
                requiring_arms[display_path][name].append(arm)
    return requiring_arms


def parse_files(
    contents_by_path: dict[str, Any], active_arms: Sequence[Arm], registry: StrategyRegistry
) -> dict[str, dict[str, DataNeed]]:
    """Check every inputs file and build a DataNeed for each data need written in it.

    Parameters
    ----------
    contents_by_path
        The loaded contents of each inputs file, from `reader.read_files`. The key is the
        file's path relative to the inputs directory, such as `nigeria/wheat.yaml`,
        `nigeria/location.yaml` or `global.yaml`. The value is the file's top-level
        mapping, or None when the file is empty, or is a `location.yaml` or `global.yaml`
        that does not exist.
    active_arms
        The active arms. They decide which data need names each file may hold and which
        ones each file must hold.
    registry
        Every compute strategy. A data need must name one of them.

    Returns
    -------
        The data needs of each file, as `{path: {data need name: DataNeed}}`. The path is
        the same key as in `contents_by_path`, such as `nigeria/wheat.yaml`. The data
        need name is the top-level key written in that file, such as `consumption` or
        `iron_baseline_concentration`. Every path in `contents_by_path` has an entry,
        which is empty for a file with no data needs.

    Raises
    ------
    InputError
        With every problem found: unknown or misplaced data needs, bad fields, unknown
        compute strategies, and data needs that an arm requires but its file lacks.
    """
    need_kinds_by_path = data_need.expand_kinds(data_need.DATA_NEED_KINDS, active_arms)
    requiring_arms_by_path = _get_requiring_arms(active_arms)
    scope_for_name = {
        name: need_kind.scope
        for need_kind_for_name in need_kinds_by_path.values()
        for name, need_kind in need_kind_for_name.items()
    }
    parsed = {}
    problems = []
    for display_path, contents in contents_by_path.items():
        parsed[display_path], file_problems = parse_file(
            display_path=display_path,
            contents=contents,
            need_kind_for_name=need_kinds_by_path[display_path],
            requiring_arms=requiring_arms_by_path[display_path],
            scope_for_name=scope_for_name,
            registry=registry,
        )
        problems.extend(file_problems)
    if problems:
        raise InputError(problems)
    return parsed
