"""Check the content of one data need: its fields, its sources and its parameters.

The checks also cover the fields of a group and of a data need in a group. The data
needs of a group use the sources of the group.

`check_microdata` checks the `microdata` section of a location file, which is not a data
need. `loader.load_microdata_settings` calls it.

The parser calls the other checks before it builds an InputDataNeed. Each check adds
its problems to a ProblemCollector. The checks of a file as a whole are in the parser, and
the checks of values and files are in the resolve stage.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from lsff_utils.data_prep.compute import strategies
from lsff_utils.data_prep.inputs import fields, reader
from lsff_utils.data_prep.inputs.source import ParameterReference
from lsff_utils.data_prep.layout import GLOBAL_FILE, Scope

if TYPE_CHECKING:
    from collections.abc import Collection
    from typing import Any

    from lsff_utils.data_prep.compute.strategies import Strategy, StrategyRegistry
    from lsff_utils.data_prep.inputs.errors import ProblemCollector
    from lsff_utils.data_prep.inputs.fields import Field
    from lsff_utils.data_prep.inputs.input_data_need import DataNeedGroup, DataNeedKind
    from lsff_utils.data_prep.inputs.source import Source


def check_need_fields(
    display_path: str,
    name: str,
    body: Mapping[Any, Any],
    line: int,
    problems: ProblemCollector,
    group: DataNeedGroup | None = None,
) -> bool:
    """Add the field and type problems of one data need.

    `body` is the data need's mapping as loaded, and `line` is the line of the data need's
    key. `group` is the data need's group, or None for a data need that is not in a
    group.

    A data need that is not in a group must have every field. A data need in a group has
    no `sources`, and it or its group must give each decision field.

    Return whether the fields have no problems.
    """
    count = problems.count
    owner = f"data need '{name}'"
    if group is None:
        allowed_fields = fields.NON_GROUP_NEED_FIELDS
    else:
        allowed_fields = fields.GROUP_NEED_FIELDS
    # The fields of the data need must be known and of the right type, with the required
    # ones
    _check_fields(
        display_path=display_path,
        mapping=body,
        line=line,
        owner=owner,
        allowed_fields=allowed_fields,
        problems=problems,
    )
    if group is not None:
        # Each decision field must be on the data need or on the group
        for field in fields.DECISION_FIELDS:
            if field not in body and getattr(group, field) is None:
                message = (
                    f"{owner} is missing '{field}'; give it on the data need or on the "
                    f"group '{group.name}'"
                )
                problems.add(display_path, line, message)
    return problems.count == count


def check_group_fields(
    display_path: str,
    name: str,
    body: Mapping[Any, Any],
    line: int,
    problems: ProblemCollector,
) -> bool:
    """Add the field and type problems of one group, and a problem if it has no data needs.

    `body` is the group's mapping as loaded, and `line` is the line of the group's key.
    This does not check the sources or the data needs under `data_needs`. Return whether
    the fields have no problems.
    """
    count = problems.count
    owner = f"group '{name}'"
    # The fields of a group must be known and of the right type, with the required ones
    _check_fields(
        display_path=display_path,
        mapping=body,
        line=line,
        owner=owner,
        allowed_fields=fields.GROUP_FIELDS,
        problems=problems,
    )
    # A group must have at least one data need. For `data_needs` that is not a mapping,
    # _check_fields reported the problem.
    data_needs = body.get("data_needs")
    if isinstance(data_needs, Mapping) and not data_needs:
        data_needs_line = reader.get_key_line(body, "data_needs", line)
        message = f"'data_needs' of {owner} is empty; give at least one data need"
        problems.add(display_path, data_needs_line, message)
    return problems.count == count


def _check_fields(
    display_path: str,
    mapping: Mapping[Any, Any],
    line: int,
    owner: str,
    allowed_fields: dict[str, Field],
    problems: ProblemCollector,
) -> bool:
    """Add a problem for each unknown, wrongly typed and missing field.

    `allowed_fields` is the fields that the owner can have, such as `fields.SOURCE_FIELDS`.
    `owner` is like "source 'nfcms'". Return whether the fields have no problems.
    """
    count = problems.count
    for field, value in mapping.items():
        field_line = reader.get_key_line(mapping, field, line)
        # Each field must be one that the owner can have
        if field not in allowed_fields:
            problems.add(display_path, field_line, f"unknown field '{field}' in {owner}")
            continue
        # Each field must have a value that its kind allows
        allowed_field = allowed_fields[field]
        if not allowed_field.matches(value):
            message = f"'{field}' of {owner} must be {allowed_field.description}"
            problems.add(display_path, field_line, message)
    # Each required field must be present
    for field in fields.list_required_fields(allowed_fields):
        if field not in mapping:
            problems.add(display_path, line, f"{owner} is missing '{field}'")
    return problems.count == count


def check_microdata(
    display_path: str,
    body: Any,
    line: int,
    problems: ProblemCollector,
) -> bool:
    """Add the problems of the `microdata` section of a location file.

    The section must be a mapping of survey name to settings. Each survey must be one of
    `fields.MICRODATA_SURVEY_FIELDS`, with its settings. A `dhs` survey whose
    `maternal_mortality` is `household_deaths` must also give `households`, the file that
    the method reads. This does not check that the survey files exist.

    `body` is the section as loaded, and `line` is the line of its key. Return whether the
    section has no problems.
    """
    count = problems.count
    section = f"'{fields.MICRODATA_KEY}'"
    if not isinstance(body, Mapping):
        message = f"{section} must be a mapping of survey name to settings"
        problems.add(display_path, line, message)
        return False
    for survey, settings in body.items():
        survey_line = reader.get_key_line(body, survey, line)
        # Each survey must be one that has an extractor
        if survey not in fields.MICRODATA_SURVEY_FIELDS:
            problems.add(display_path, survey_line, f"unknown survey '{survey}' in {section}")
            continue
        owner = f"survey '{survey}'"
        if not isinstance(settings, Mapping):
            message = f"{owner} in {section} must be a mapping of settings"
            problems.add(display_path, survey_line, message)
            continue
        # The settings must be known and of the right type, with the required ones
        _check_fields(
            display_path=display_path,
            mapping=settings,
            line=survey_line,
            owner=owner,
            allowed_fields=fields.MICRODATA_SURVEY_FIELDS[survey],
            problems=problems,
        )
        # The household deaths are in the households file, so the method needs that file
        if (
            survey == "dhs"
            and settings.get("maternal_mortality") == fields.HOUSEHOLD_DEATHS
            and "households" not in settings
        ):
            method_line = reader.get_key_line(settings, "maternal_mortality", survey_line)
            message = (
                f"{owner} is missing 'households', which 'maternal_mortality' needs when it "
                f"is '{fields.HOUSEHOLD_DEATHS}'"
            )
            problems.add(display_path, method_line, message)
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
    # A source with a reserved name looks its values up in an extract
    is_lookup = name in fields.LOOKUP_SOURCES
    scope = Scope.from_path(display_path)
    # A lookup takes its location from its file, and the global file has none
    if is_lookup and scope == Scope.GLOBAL:
        message = f"{owner} looks its values up by location, so it cannot be in {GLOBAL_FILE}"
        problems.add(display_path, line, message)
    # Some lookups also take their vehicle from the file, and only an arm file has one
    elif name in fields.ARM_ONLY_LOOKUP_SOURCES and scope != Scope.ARM:
        message = (
            f"{owner} looks its values up by vehicle, so it must be in an arm file, "
            f"{Scope.ARM.describe_file()}"
        )
        problems.add(display_path, line, message)
    # The fields must be known and typed, with `values` for a lookup or else a citation
    _check_fields(
        display_path=display_path,
        mapping=body,
        line=line,
        owner=owner,
        allowed_fields=fields.LOOKUP_SOURCE_FIELDS if is_lookup else fields.SOURCE_FIELDS,
        problems=problems,
    )
    if is_lookup:
        _check_lookup_source(
            name=name, body=body, line=line, display_path=display_path, problems=problems
        )
        return problems.count == count
    # A source must give its data in exactly one way
    kinds = [kind for kind in fields.SOURCE_KINDS if kind in body]
    if len(kinds) != 1:
        message = f"{owner} needs exactly one of {', '.join(fields.SOURCE_KINDS)}"
        problems.add(display_path, line, message)
    elif kinds[0] in fields.VALUE_KINDS:
        _check_source_unit(
            name=name, body=body, line=line, display_path=display_path, problems=problems
        )
    else:
        _check_values_source(
            name=name, body=body, line=line, display_path=display_path, problems=problems
        )
    return problems.count == count


def _check_lookup_source(
    name: str,
    body: Mapping[Any, Any],
    line: int,
    display_path: str,
    problems: ProblemCollector,
) -> None:
    """Add the problems of a lookup source's values, which give its filters and units.

    Each lookup source has its own filters, so a filter of another source is unknown.
    """
    # For `values` that is not a mapping of mappings, _check_fields reported the problem
    if not fields.is_mapping_of_mappings(body.get("values")):
        return
    _check_named_values(
        source_name=name,
        body=body,
        line=line,
        display_path=display_path,
        value_fields=fields.LOOKUP_VALUE_FIELDS[name],
        kinds=(),
        problems=problems,
    )


def _check_source_unit(
    name: str,
    body: Mapping[Any, Any],
    line: int,
    display_path: str,
    problems: ProblemCollector,
) -> None:
    """Add a problem if a `value` or `file` source has no unit or an unknown unit."""
    if "units" not in body:
        problems.add(display_path, line, f"source '{name}' is missing 'units'")
        return
    _check_unit_is_known(
        body=body,
        source_name=name,
        display_path=display_path,
        line=line,
        problems=problems,
    )


def _check_values_source(
    name: str,
    body: Mapping[Any, Any],
    line: int,
    display_path: str,
    problems: ProblemCollector,
) -> None:
    """Add the problems of a source with named values, each of which has its own units."""
    # The units of named values go under each value, not on the source
    if "units" in body:
        units_line = reader.get_key_line(body, "units", line)
        message = f"'units' of source '{name}' goes under each of its values"
        problems.add(display_path, units_line, message)
        return
    # For `values` that is not a mapping of mappings, _check_fields reported the problem
    if not fields.is_mapping_of_mappings(body["values"]):
        return
    _check_named_values(
        source_name=name,
        body=body,
        line=line,
        display_path=display_path,
        value_fields=fields.NAMED_VALUE_FIELDS,
        kinds=fields.VALUE_KINDS,
        problems=problems,
    )


def _check_unit_is_known(
    body: Mapping[Any, Any],
    source_name: str,
    display_path: str,
    line: int,
    problems: ProblemCollector,
) -> None:
    """Add a problem if the `units` of a source or of a named value is not a known unit.

    Whether the unit fits the parameter that uses it is checked in _check_parameter_unit.
    """
    unit = body.get("units")
    # For `units` that is not a string, _check_fields reported the problem
    if isinstance(unit, str) and unit not in strategies.KNOWN_UNITS:
        problems.add(display_path, line, f"source '{source_name}': unknown unit '{unit}'")


def _check_named_values(
    source_name: str,
    body: Mapping[Any, Any],
    line: int,
    display_path: str,
    value_fields: dict[str, Field],
    kinds: tuple[str, ...],
    problems: ProblemCollector,
) -> None:
    """Add the problems of the entries under a source's `values`.

    `body` is the source's mapping as loaded, and `line` is the line of the source's key.
    `values` must be a mapping whose entries are mappings. Each entry must have the
    fields of `value_fields`, and exactly one of `kinds` if `kinds` is not empty.
    """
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
        # The fields of a value must be known and of the right type
        _check_fields(
            display_path=display_path,
            mapping=entry,
            line=entry_line,
            owner=owner,
            allowed_fields=value_fields,
            problems=problems,
        )
        # A value must give its data in exactly one way, such as a number or a file
        if kinds and len([kind for kind in kinds if kind in entry]) != 1:
            message = f"{owner} needs exactly one of {', '.join(kinds)}"
            problems.add(display_path, entry_line, message)
        # The unit of a value must be a known unit
        _check_unit_is_known(
            body=entry,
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
    parameters: Mapping[Any, Any],
    parameters_line: int,
    strategy: Strategy,
    problems: ProblemCollector,
) -> None:
    """Add a problem if a data need's parameter names are not the ones its strategy takes.

    `parameters` is the data need's `parameters` field, and `parameters_line` is its line.
    The identity strategy takes one parameter, `value`, which is the value of the data
    need. Every other strategy takes the parameters of its function.
    """
    names = sorted(str(parameter) for parameter in parameters)
    # The identity strategy takes the value of the data need as its one parameter
    if strategy.name == strategies.IDENTITY:
        if names != [strategies.VALUE]:
            message = (
                f"identity takes one parameter, '{strategies.VALUE}', for "
                f"'{need_name}', got {names}"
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
    parameter. For the identity strategy, which does not convert, it must be the unit of the
    data need kind.
    """
    source_value = source.get_value(value_name)
    unit = source_value.unit
    what = source.name if value_name is None else value_name
    # The identity strategy does not convert, so the unit must be the one of the kind
    if strategy.name == strategies.IDENTITY:
        if unit != need_kind.unit:
            message = (
                f"source '{source.name}' gives '{what}' in {unit}, but data need "
                f"'{need_name}' uses identity, which does not convert units, so it "
                f"must be given in {need_kind.unit}"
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
