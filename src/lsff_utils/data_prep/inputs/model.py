"""Data needs and sources as written in the YAML, with their line numbers."""

import dataclasses
import datetime
from collections import defaultdict
from collections.abc import Mapping
from typing import Any, Callable, Sequence

from lsff_utils.data_prep.inputs import spec
from lsff_utils.data_prep.inputs.errors import InputError, Problem
from lsff_utils.data_prep.inputs.spec import Arm, DataNeedKind
from lsff_utils.data_prep.strategies import StrategyRegistry

SOURCE_KINDS = ("value", "values", "file", "gates_foundation", "lit", "hces", "dhs")
VALUE_KINDS = ("value", "file")
UNSUPPORTED_KINDS = ("gates_foundation", "lit", "hces", "dhs")
_LEVEL_FILES = {
    "arm": "an arm's <location>/<vehicle>.yaml",
    "location": f"a <location>/{spec.LOCATION_FILE}",
    "global": spec.GLOBAL_FILE,
}


def get_key_line(mapping: Any, key: Any, default: int) -> int:
    """The 1-based line of a key in a loaded mapping, or `default` if it has none."""
    return getattr(mapping, "lines", {}).get(key, default)


@dataclasses.dataclass(frozen=True)
class Source:
    """One source of a data need, as written in the YAML."""

    name: str
    """The source's key under `sources`, such as `nfcms_2021`."""
    fields: Mapping[Any, Any]
    """The source's fields as loaded, such as `citation` and `value`."""
    line: int
    """The 1-based line of the source's key."""


@dataclasses.dataclass(frozen=True)
class DataNeed:
    """One data need, as written in the YAML."""

    name: str
    """The data need's top-level key, such as `consumption`."""
    kind: DataNeedKind
    """The kind of data need this is an example of."""
    fields: Mapping[Any, Any]
    """The data need's fields as loaded, such as `reason` and `parameters`."""
    sources: dict[str, Source]
    """The data need's sources, by name."""
    path: str
    """The file, relative to the inputs directory."""
    line: int
    """The 1-based line of the data need's key."""

    @property
    def compute_strategy(self) -> str:
        """The name of the compute strategy."""
        return str(self.fields["compute_strategy"])

    @property
    def parameters(self) -> dict[str, str]:
        """The source reference of each parameter, such as `nfcms_2021.mean`."""
        return {str(key): str(value) for key, value in self.fields["parameters"].items()}

    def get_field_line(self, field: str) -> int:
        """The 1-based line of one of the data need's fields."""
        return get_key_line(self.fields, field, self.line)

    def get_parameter_line(self, parameter: str) -> int:
        """The 1-based line of one parameter under `parameters`."""
        return get_key_line(
            self.fields["parameters"], parameter, self.get_field_line("parameters")
        )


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
        field_line = get_key_line(mapping, field, line)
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
        line = get_key_line(source.fields, "units", source.line)
        message = f"'units' of source '{source.name}' goes under each of its values"
        return [Problem(display_path, line, message)]
    values = source.fields["values"]
    if not _is_mapping_of_mappings(values):
        return []
    problems = []
    for value_name, entry in values.items():
        line = get_key_line(values, value_name, source.line)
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
        strategy_line = get_key_line(body, "compute_strategy", line)
        message = f"unknown compute strategy '{strategy_name}'"
        return None, [Problem(display_path, strategy_line, message)]
    raw_sources = body["sources"]
    sources = {
        str(source_name): Source(
            str(source_name), source_body, get_key_line(raw_sources, source_name, line)
        )
        for source_name, source_body in raw_sources.items()
    }
    return DataNeed(name, need_kind, body, sources, display_path, line), []


def parse_file(
    display_path: str,
    contents: Any,
    expected: dict[str, DataNeedKind],
    belongs_in: dict[str, str],
    registry: StrategyRegistry,
) -> tuple[dict[str, DataNeed], list[Problem]]:
    """Check a file's data needs and fields, and build its `DataNeed`s."""
    if contents is None:
        return {}, []
    if not isinstance(contents, Mapping):
        message = f"{display_path} must be a mapping of data needs"
        return {}, [Problem(display_path, 1, message)]
    needs = {}
    problems = []
    for raw_name, body in contents.items():
        name = str(raw_name)
        line = get_key_line(contents, raw_name, 1)
        if name not in expected:
            if name in belongs_in:
                message = f"'{name}' belongs in {belongs_in[name]}"
            else:
                message = f"unknown data need '{name}'"
            problems.append(Problem(display_path, line, message))
            continue
        need, need_problems = _parse_need(
            display_path, name, expected[name], body, line, registry
        )
        problems.extend(need_problems)
        if need is not None:
            needs[name] = need
    return needs, problems


def _get_file_level(display_path: str) -> str:
    """Whether a file is an arm, location or global file, from its path."""
    if display_path == spec.GLOBAL_FILE:
        return "global"
    if display_path.endswith(f"/{spec.LOCATION_FILE}"):
        return "location"
    return "arm"


def _check_required_needs(
    contents_by_path: dict[str, Any], arms: Sequence[Arm]
) -> list[Problem]:
    """A problem for each data need an arm requires that its file does not hold.

    This looks at the keys written in each file, not at the data needs that parsed, so a
    data need with a bad field is reported once, for its field, and not also as missing.
    """
    missing: defaultdict[tuple[str, str], list[Arm]] = defaultdict(list)
    for arm in arms:
        for need_kind in spec.DATA_NEED_KINDS:
            if not need_kind.required(arm):
                continue
            display_path = spec.get_file_for_level(need_kind.level, arm)
            contents = contents_by_path[display_path]
            if contents is not None and not isinstance(contents, Mapping):
                continue  # parse_file already reports that the file is not a mapping
            written = {str(key) for key in contents or {}}
            for name in spec.get_names_for_arm(need_kind, arm):
                if name not in written:
                    missing[(display_path, name)].append(arm)
    return [
        Problem(
            display_path,
            1,
            f"missing data need '{name}', required for "
            + ", ".join(f"{arm.location} {arm.vehicle}" for arm in requiring),
        )
        for (display_path, name), requiring in missing.items()
    ]


def parse_files(
    contents_by_path: dict[str, Any], arms: Sequence[Arm], registry: StrategyRegistry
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
    arms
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
    expected_by_file = spec.expand_kinds(spec.DATA_NEED_KINDS, arms)
    level_for_name = {
        name: need_kind.level
        for need_kind in spec.DATA_NEED_KINDS
        for arm in arms
        for name in spec.get_names_for_arm(need_kind, arm)
    }
    parsed = {}
    problems = []
    for display_path, contents in contents_by_path.items():
        file_level = _get_file_level(display_path)
        belongs_in = {
            name: _LEVEL_FILES[level]
            for name, level in level_for_name.items()
            if level != file_level
        }
        parsed[display_path], file_problems = parse_file(
            display_path,
            contents,
            expected_by_file[display_path],
            belongs_in,
            registry,
        )
        problems.extend(file_problems)
    problems.extend(_check_required_needs(contents_by_path, arms))
    if problems:
        raise InputError(problems)
    return parsed
