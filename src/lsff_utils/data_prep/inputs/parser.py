"""Parse each inputs file: check its data needs and fields, and build its DataNeeds."""

import dataclasses
import datetime
import itertools
from collections import defaultdict
from collections.abc import Collection, Mapping
from typing import Any, Callable, Sequence

from lsff_utils.data_prep import strategies
from lsff_utils.data_prep.inputs import data_need, layout, reader
from lsff_utils.data_prep.inputs.arms import Arm
from lsff_utils.data_prep.inputs.data_need import (
    DataNeed,
    DataNeedKind,
    Source,
)
from lsff_utils.data_prep.inputs.errors import ProblemCollector
from lsff_utils.data_prep.inputs.layout import Scope
from lsff_utils.data_prep.strategies import Strategy, StrategyRegistry

SOURCE_KINDS = ("value", "values", "file", "gates_foundation", "lit", "hces", "dhs")
VALUE_KINDS = ("value", "file")
UNSUPPORTED_KINDS = ("gates_foundation", "lit", "hces", "dhs")


def is_number(value: Any) -> bool:
    """Whether a value is an int or a float, and not a bool."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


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


@dataclasses.dataclass(frozen=True)
class FieldType:
    """The type that a field must have."""

    matches: Callable[[Any], bool]
    """Whether a value has this type."""
    description: str
    """The type in words, for the problem message, such as `a string`."""


_ANY = FieldType(_is_any_value, "any value")
_STRING = FieldType(_is_string, "a string")
_DATE_OR_STRING = FieldType(_is_date_or_string, "a date or a string")
_NUMBER_OR_STRING = FieldType(_is_number_or_string, "a number or a string")

_NEED_TYPES: dict[str, FieldType] = {
    "reason": _STRING,
    "decider": _STRING,
    "date_of_decision": _DATE_OR_STRING,
    "compute_strategy": _STRING,
    "parameters": FieldType(_is_string_mapping, "a mapping of parameter name to source name"),
    "sources": FieldType(_is_mapping_of_mappings, "a mapping of source name to mapping"),
}

_SOURCE_TYPES: dict[str, FieldType] = {
    "citation": _STRING,
    "year": _NUMBER_OR_STRING,
    "units": _STRING,
    **{kind: _ANY for kind in SOURCE_KINDS},
    "values": FieldType(
        _is_mapping_of_mappings, "a mapping of value name to its value and units"
    ),
    "file": _STRING,
}

_NAMED_VALUE_TYPES: dict[str, FieldType] = {
    "value": _ANY,
    "file": _STRING,
    "units": _STRING,
}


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
        if field not in field_types:
            problems.add(display_path, field_line, f"unknown field '{field}' in {owner}")
            continue
        field_type = field_types[field]
        if not field_type.matches(value):
            message = f"'{field}' of {owner} must be {field_type.description}"
            problems.add(display_path, field_line, message)
    for field in required:
        if field not in mapping:
            problems.add(display_path, line, f"{owner} is missing '{field}'")
    return problems.count == count


def _check_unit_is_known(
    fields: Mapping[Any, Any],
    source_name: str,
    display_path: str,
    line: int,
    problems: ProblemCollector,
) -> None:
    """Add a problem if the `units` of a source or of a named value is not a known unit.

    Whether the unit fits the parameter that uses it is checked in the resolve stage.
    """
    unit = fields.get("units")
    # For `units` that is not a string, _check_fields reported the problem
    if isinstance(unit, str) and unit not in strategies.KNOWN_UNITS:
        problems.add(display_path, line, f"source '{source_name}': unknown unit '{unit}'")


def _check_source(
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
    _check_fields(
        display_path=display_path,
        mapping=body,
        line=line,
        owner=owner,
        field_types=_SOURCE_TYPES,
        required=("citation",),
        problems=problems,
    )
    kinds = [kind for kind in SOURCE_KINDS if kind in body]
    if len(kinds) != 1:
        message = f"{owner} needs exactly one of {', '.join(SOURCE_KINDS)}"
        problems.add(display_path, line, message)
    elif kinds[0] in UNSUPPORTED_KINDS:
        message = f"'{kinds[0]}' sources are not supported yet"
        problems.add(display_path, line, message)
    elif kinds[0] in VALUE_KINDS and "units" not in body:
        problems.add(display_path, line, f"{owner} is missing 'units'")
    elif kinds[0] in VALUE_KINDS:
        _check_unit_is_known(
            fields=body,
            source_name=name,
            display_path=display_path,
            line=line,
            problems=problems,
        )
    elif kinds[0] == "values" and _is_mapping_of_mappings(body["values"]):
        # For `values` of another shape, _check_fields above reported the problem
        _check_named_values(
            source_name=name,
            body=body,
            line=line,
            display_path=display_path,
            problems=problems,
        )
    return problems.count == count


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
    if "units" in body:
        units_line = reader.get_key_line(body, "units", line)
        message = f"'units' of source '{source_name}' goes under each of its values"
        problems.add(display_path, units_line, message)
        return
    values = body["values"]
    if not values:
        values_line = reader.get_key_line(body, "values", line)
        message = f"'values' of source '{source_name}' is empty; give at least one value"
        problems.add(display_path, values_line, message)
        return
    for value_name, entry in values.items():
        entry_line = reader.get_key_line(values, value_name, line)
        owner = f"value '{value_name}' of source '{source_name}'"
        _check_fields(
            display_path=display_path,
            mapping=entry,
            line=entry_line,
            owner=owner,
            field_types=_NAMED_VALUE_TYPES,
            required=("units",),
            problems=problems,
        )
        if sum(kind in entry for kind in VALUE_KINDS) != 1:
            message = f"{owner} needs exactly one of {', '.join(VALUE_KINDS)}"
            problems.add(display_path, entry_line, message)
        _check_unit_is_known(
            fields=entry,
            source_name=source_name,
            display_path=display_path,
            line=entry_line,
            problems=problems,
        )


def _parse_source(
    name: str,
    body: Mapping[Any, Any],
    line: int,
    display_path: str,
    problems: ProblemCollector,
) -> Source | None:
    """Check one source and build its Source.

    `body` is the source's mapping as loaded, and `line` is the line of the source's key.
    If the source has a problem, add it and return None.
    """
    source_is_valid = _check_source(
        name=name,
        body=body,
        line=line,
        display_path=display_path,
        problems=problems,
    )
    if not source_is_valid:
        return None
    return Source.from_fields(name, body, line)


def _parse_need(
    display_path: str,
    name: str,
    need_kind: DataNeedKind,
    body: Any,
    line: int,
    registry: StrategyRegistry,
    problems: ProblemCollector,
) -> DataNeed | None:
    """Check one data need's fields, sources and references, and build its DataNeed.

    If the data need has a problem, add it and return None.
    """
    if not isinstance(body, Mapping):
        problems.add(display_path, line, f"data need '{name}' must be a mapping of fields")
        return None
    owner = f"data need '{name}'"
    fields_are_valid = _check_fields(
        display_path=display_path,
        mapping=body,
        line=line,
        owner=owner,
        field_types=_NEED_TYPES,
        required=tuple(_NEED_TYPES),
        problems=problems,
    )
    if not fields_are_valid:
        return None
    strategy_name = body["compute_strategy"]
    if not registry.has_strategy(strategy_name):
        strategy_line = reader.get_key_line(body, "compute_strategy", line)
        message = f"unknown compute strategy '{strategy_name}'"
        problems.add(display_path, strategy_line, message)
        return None
    count = problems.count
    raw_sources = body["sources"]
    sources = {}
    invalid_source_names = set()
    for key, source_body in raw_sources.items():
        source_name = str(key)
        source = _parse_source(
            name=source_name,
            body=source_body,
            line=reader.get_key_line(raw_sources, key, line),
            display_path=display_path,
            problems=problems,
        )
        if source is None:
            invalid_source_names.add(source_name)
        else:
            sources[source_name] = source
    _check_parameters(
        display_path=display_path,
        need_name=name,
        need_kind=need_kind,
        parameters=body["parameters"],
        parameters_line=reader.get_key_line(body, "parameters", line),
        sources=sources,
        invalid_source_names=invalid_source_names,
        strategy=registry.get_strategy(strategy_name),
        problems=problems,
    )
    if problems.count != count:
        return None
    return DataNeed.from_fields(
        name=name,
        kind=need_kind,
        fields=body,
        sources=sources,
        path=display_path,
        line=line,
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
    if strategy.name == strategies.IDENTITY:
        value_names = sorted(need_kind.value_names)
        if names != value_names:
            message = (
                f"identity parameters must be the value names of '{need_name}': "
                f"{value_names}, got {names}"
            )
            problems.add(display_path, parameters_line, message)
    elif set(names) != set(strategy.parameter_names):
        message = (
            f"compute strategy '{strategy.name}' takes parameters "
            f"{sorted(strategy.parameter_names)}, got {names}"
        )
        problems.add(display_path, parameters_line, message)


def _check_parameters(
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
    _check_parameter_names(
        display_path=display_path,
        need_name=need_name,
        need_kind=need_kind,
        parameters=parameters,
        parameters_line=parameters_line,
        strategy=strategy,
        problems=problems,
    )
    for parameter, reference in parameters.items():
        line = reader.get_key_line(parameters, parameter, parameters_line)
        source_name, dot, value_name = str(reference).partition(".")
        if source_name in invalid_source_names:
            continue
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
        names_a_value = bool(dot)
        if has_named_values and not names_a_value:
            example = parameter if str(parameter) in value_names else value_names[0]
            message = (
                f"parameter '{parameter}' names the named set '{source_name}'; name one "
                f"of its values, such as '{source_name}.{example}'"
            )
            problems.add(display_path, line, message)
        elif names_a_value and not has_named_values:
            message = f"source '{source_name}' has no named values"
            problems.add(display_path, line, message)
        elif names_a_value and value_name not in value_names:
            message = f"source '{source_name}' has no value '{value_name}'"
            problems.add(display_path, line, message)
        else:
            _check_parameter_unit(
                display_path=display_path,
                need_name=need_name,
                need_kind=need_kind,
                parameter=str(parameter),
                source=source,
                value_name=value_name if names_a_value else None,
                strategy=strategy,
                problems=problems,
            )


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
    if strategy.name == strategies.IDENTITY:
        target = need_kind.units.get(parameter)
        if target is not None and unit != target:
            message = (
                f"source '{source.name}' gives '{what}' in {unit}, but data need "
                f"'{need_name}' uses identity, which does not convert units, so it "
                f"must be given in {target}"
            )
            problems.add(display_path, source_value.line, message)
    else:
        target = strategy.units.get(parameter)
        if target is not None and not strategies.can_convert(unit, target):
            message = (
                f"source '{source.name}' gives '{what}' in {unit}, but compute strategy "
                f"'{strategy.name}' expects {target} for parameter '{parameter}'"
            )
            problems.add(display_path, source_value.line, message)


def _get_names_for_arm(need_kind: DataNeedKind, arm: Arm) -> list[str]:
    """The concrete data need names a kind gives for one arm."""
    fortificants = arm.fortificants if "{fortificant}" in need_kind.name else ("",)
    vehicles = (arm.vehicle,) if "{vehicle}" in need_kind.name else ("",)
    return [
        need_kind.name.replace("{fortificant}", fortificant).replace("{vehicle}", vehicle)
        for fortificant, vehicle in itertools.product(fortificants, vehicles)
    ]


@dataclasses.dataclass(frozen=True)
class AllowedName:
    """A data need name that one inputs file may hold."""

    name: str
    """The filled-in name, such as `iron_baseline_coverage`."""
    kind: DataNeedKind
    """The kind that gives the name, such as `{fortificant}_baseline_coverage`."""
    requiring_arms: list[Arm] = dataclasses.field(default_factory=list)
    """The arms that require a data need of this name in the file. Empty if none does."""


def build_allowed_names(
    kinds: Sequence[DataNeedKind], arms: Sequence[Arm]
) -> defaultdict[str, dict[str, AllowedName]]:
    """Return the data need names each inputs file may hold, with the kind of each name.

    A kind's name can contain `{fortificant}` and `{vehicle}`. For each arm, these are
    replaced with the arm's fortificants and vehicle. For a wheat arm with iron and folate:

    - `fortifiability` stays `fortifiability`.
    - `{fortificant}_baseline_coverage` becomes `iron_baseline_coverage` and
      `folate_baseline_coverage`.
    - `{vehicle}_hb_effect` becomes `wheat_hb_effect`.

    Each name goes in the file for its kind's scope. Arms share `global.yaml` and their
    location file, so those files get the names of every arm.

    A file may hold a data need that no arm requires. Each name records the arms that
    do require it, from `DataNeedKind.required`.

    Parameters
    ----------
    kinds
        The data need kinds, such as `DATA_NEED_KINDS`.
    arms
        The arms whose data need names to fill in.

    Returns
    -------
        The allowed names of each file, as `{path: {data need name: AllowedName}}`. The
        path is relative to the inputs directory, such as `nigeria/wheat.yaml`. A file that
        may hold no data needs is not a key, and looking it up gives an empty dict.
    """
    allowed_names_by_path: defaultdict[str, dict[str, AllowedName]] = defaultdict(dict)
    for arm in arms:
        for need_kind in kinds:
            allowed_names = allowed_names_by_path[layout.get_file(need_kind.scope, arm)]
            for name in _get_names_for_arm(need_kind, arm):
                if name not in allowed_names:
                    allowed_names[name] = AllowedName(name, need_kind)
                if need_kind.required(arm):
                    allowed_names[name].requiring_arms.append(arm)
    return allowed_names_by_path


def parse_file(
    display_path: str,
    contents: Any,
    allowed_names: dict[str, AllowedName],
    scope_for_name: dict[str, Scope],
    registry: StrategyRegistry,
    problems: ProblemCollector,
) -> dict[str, DataNeed]:
    """Check one file's data needs and fields, and build its `DataNeed`s.

    Two parameters are keyed by data need name. A name has its placeholders filled in,
    such as `iron_baseline_coverage`.

    Parameters
    ----------
    display_path
        The file's path relative to the inputs directory, such as `nigeria/wheat.yaml`.
    contents
        The file's loaded contents: its top-level mapping, or None for an empty or missing
        file.
    allowed_names
        Each data need name that this file may hold. A key of the file that is not a name
        here is reported as unknown or misplaced. A name here that an arm requires and
        that is not a key of the file is reported as missing.
    scope_for_name
        The scope of each data need name that any file of the active arms may hold. A key
        of the file whose name has another scope is reported with the file it belongs in.
    registry
        Every compute strategy. A data need must name one of them.
    problems
        The collector that every problem found is added to.

    Returns
    -------
        The file's data needs that have no problems, by name.
    """
    if contents is None:
        contents = {}
    if not isinstance(contents, Mapping):
        problems.add(display_path, 1, f"{display_path} must be a mapping of data needs")
        return {}
    needs = {}
    for raw_name, body in contents.items():
        name = str(raw_name)
        line = reader.get_key_line(contents, raw_name, 1)
        if name not in allowed_names:
            scope = scope_for_name.get(name)
            if scope is not None and scope != layout.get_scope(display_path):
                message = f"'{name}' belongs in {layout.describe_file(scope)}"
            else:
                message = f"unknown data need '{name}'"
            problems.add(display_path, line, message)
            continue
        need = _parse_need(
            display_path, name, allowed_names[name].kind, body, line, registry, problems
        )
        if need is not None:
            needs[name] = need
    # Compare with the keys written in the file, not with the data needs that parsed, so
    # a data need with a bad field is reported once, for its field, and not also as missing
    written = {str(raw_name) for raw_name in contents}
    for name, allowed_name in allowed_names.items():
        if allowed_name.requiring_arms and name not in written:
            arm_names = ", ".join(
                f"{arm.location} {arm.vehicle}" for arm in allowed_name.requiring_arms
            )
            message = f"missing data need '{name}', required for {arm_names}"
            problems.add(display_path, 1, message)
    return needs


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
        compute strategies, parameter references that do not fit their source, problems in
        the sources that the parameters name, and data needs that an arm requires but its
        file lacks.
    """
    allowed_names_by_path = build_allowed_names(data_need.DATA_NEED_KINDS, active_arms)
    scope_for_name = {
        name: allowed_name.kind.scope
        for allowed_names in allowed_names_by_path.values()
        for name, allowed_name in allowed_names.items()
    }
    parsed = {}
    with ProblemCollector() as problems:
        for display_path, contents in contents_by_path.items():
            parsed[display_path] = parse_file(
                display_path=display_path,
                contents=contents,
                allowed_names=allowed_names_by_path[display_path],
                scope_for_name=scope_for_name,
                registry=registry,
                problems=problems,
            )
    return parsed
