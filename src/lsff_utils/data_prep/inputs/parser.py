"""Parse each inputs file: check its data needs and fields, and build its DataNeeds."""

from __future__ import annotations

import dataclasses
from collections import defaultdict
from collections.abc import Mapping
from typing import TYPE_CHECKING, NamedTuple

from lsff_utils.data_prep.inputs import data_need, reader, validation
from lsff_utils.data_prep.inputs.data_need import DataNeed, DataNeedGroup, Source
from lsff_utils.data_prep.inputs.errors import ProblemCollector
from lsff_utils.data_prep.inputs.layout import Scope
from lsff_utils.data_prep.strategies import StrategyRegistry

if TYPE_CHECKING:
    from typing import Any, Sequence

    from lsff_utils.data_prep.inputs.arms import Arm
    from lsff_utils.data_prep.inputs.data_need import DataNeedKind


class FilledKind(NamedTuple):
    """A kind with its placeholders filled in: the kind, and the values that fill its name.

    For example, `{fortificant}_baseline_coverage` with the fortificant `iron`. Its short
    name is `iron_baseline_coverage`.
    """

    kind: DataNeedKind
    """The kind, such as `{fortificant}_baseline_coverage`."""
    fortificant: str | None
    """The fortificant that fills the name, such as `iron`. None if the kind's name does
    not have `{fortificant}`."""
    vehicle: str | None
    """The vehicle that fills the name, such as `wheat`. None if the kind's name does not
    have `{vehicle}`."""

    @property
    def group_name(self) -> str | None:
        """The filled-in name of the group, such as `consumption` or `iron_intervention`.
        None for a kind that is not in a group."""
        group_kind = self.kind.group_kind
        return None if group_kind is None else self._fill(group_kind.name)

    @property
    def short_name(self) -> str:
        """The filled-in name without the group name, such as `share` or
        `iron_baseline_coverage`."""
        return self._fill(self.kind.short_name)

    def _fill(self, name: str) -> str:
        """Return a name of the kind with the fortificant and the vehicle filled in."""
        # `format` ignores a value that the name has no placeholder for, so None never
        # fills a name
        return name.format(fortificant=self.fortificant, vehicle=self.vehicle)


@dataclasses.dataclass(frozen=True)
class _AllowedDataNeed:
    """A data need that one inputs file may hold: what is known before the file is read."""

    filled_kind: FilledKind
    """The data need's kind, and the fortificant and the vehicle that fill the kind's
    name."""
    requiring_arms: list[Arm] = dataclasses.field(default_factory=list)
    """The arms that require this data need in the file. Empty if none does."""


@dataclasses.dataclass(frozen=True)
class _AllowedContents:
    """The data needs and the groups that one inputs file may hold.

    Each name has its placeholders filled in, such as `iron_baseline_coverage`.
    """

    data_needs: dict[str, _AllowedDataNeed] = dataclasses.field(default_factory=dict)
    """Each data need that is not in a group, by name."""
    groups: dict[str, dict[str, _AllowedDataNeed]] = dataclasses.field(default_factory=dict)
    """The data needs of each group, as `{group name: {short name: _AllowedDataNeed}}`,
    such as `{"consumption": {"share": ...}}`."""


def parse_files(
    contents_by_path: dict[str, Any], active_arms: Sequence[Arm]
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

    Returns
    -------
        The data needs of each file, as `{path: {data need name: DataNeed}}`. The path is
        the same key as in `contents_by_path`, such as `nigeria/wheat.yaml`. The data
        need name is the top-level key written in that file, such as `fortifiability` or
        `iron_baseline_concentration`. For a data need in a group, it is the full name,
        such as `consumption.share`: a group is not an entry of its own. Every path in
        `contents_by_path` has an entry, which is empty for a file with no data needs.

    Raises
    ------
    InputError
        With every problem found: unknown or misplaced data needs and groups, bad
        fields, unknown compute strategies, problems in the sources, parameters whose
        names, references or units do not fit, and data needs that an arm requires but
        its file lacks.
    ValueError
        If the data need kinds do not fit together, as `data_need.check_kinds`
        describes.
    """
    registry = StrategyRegistry()
    allowed_contents_by_path = _build_allowed_contents(data_need.DATA_NEED_KINDS, active_arms)
    scope_for_name: dict[str, Scope] = {}
    for path, allowed_contents in allowed_contents_by_path.items():
        scope = Scope.from_path(path)
        for name in allowed_contents.data_needs:
            scope_for_name[name] = scope
        for group_name in allowed_contents.groups:
            scope_for_name[group_name] = scope
    parsed = {}
    with ProblemCollector() as problems:
        for display_path, contents in contents_by_path.items():
            parsed[display_path] = _parse_file(
                display_path=display_path,
                contents=contents,
                allowed_contents=allowed_contents_by_path[display_path],
                scope_for_name=scope_for_name,
                registry=registry,
                problems=problems,
            )
    return parsed


def _build_allowed_contents(
    kinds: Sequence[DataNeedKind], arms: Sequence[Arm]
) -> defaultdict[str, _AllowedContents]:
    """Return the data needs and the groups that each inputs file may hold.

    A kind's name can contain `{fortificant}` and `{vehicle}`. For each arm, these are
    replaced with the arm's fortificants and vehicle. For a wheat arm with iron and folate:

    - `fortifiability` stays `fortifiability`.
    - `{fortificant}_baseline_coverage` becomes `iron_baseline_coverage` and
      `folate_baseline_coverage`.
    - `{vehicle}_hb_effect` becomes `wheat_hb_effect`.
    - `share` of the group kind `consumption` becomes `share` in the group
      `consumption`.
    - `coverage` of the group kind `{fortificant}_intervention` becomes `coverage` in
      the group `iron_intervention` and `coverage` in the group `folate_intervention`.

    Each name goes in the file for its kind's scope. Arms share `global.yaml` and their
    location file, so those files get the names of every arm.

    Each allowed data need holds its `FilledKind`: its kind, and the fortificant and the
    vehicle that fill the kind's name.

    A file may hold a data need that no arm requires. Each allowed data need records the
    arms that do require it, from `DataNeedKind.required`.

    Parameters
    ----------
    kinds
        The data need kinds, such as `DATA_NEED_KINDS`.
    arms
        The arms whose data need names to fill in.

    Returns
    -------
        The allowed contents of each file, by path. The path is relative to the inputs
        directory, such as `nigeria/wheat.yaml`. A file that may hold no data needs is
        not a key, and looking it up gives empty contents.

    Raises
    ------
    ValueError
        If the kinds do not fit together, as `data_need.check_kinds` describes. The YAML
        files cannot cause this error.
    """
    allowed_contents_by_path: defaultdict[str, _AllowedContents]
    allowed_contents_by_path = defaultdict(_AllowedContents)
    data_need.check_kinds(kinds)
    for arm in arms:
        for need_kind in kinds:
            allowed_contents = allowed_contents_by_path[arm.get_file(need_kind.scope)]
            for filled_kind in fill_kind(need_kind, arm):
                group_name = filled_kind.group_name
                short_name = filled_kind.short_name
                if group_name is None:
                    allowed_data_needs = allowed_contents.data_needs
                else:
                    if group_name not in allowed_contents.groups:
                        allowed_contents.groups[group_name] = {}
                    allowed_data_needs = allowed_contents.groups[group_name]
                # Arms can share a file, so another arm may have added the name
                if short_name not in allowed_data_needs:
                    allowed_data_needs[short_name] = _AllowedDataNeed(filled_kind)
                if need_kind.required(arm):
                    allowed_data_needs[short_name].requiring_arms.append(arm)
    return allowed_contents_by_path


def fill_kind(need_kind: DataNeedKind, arm: Arm) -> list[FilledKind]:
    """Fill the placeholders of a kind's name from one arm.

    A kind whose name has `{fortificant}` gives one `FilledKind` for each fortificant of
    the arm. Any other kind gives one `FilledKind`. Each holds the arm's vehicle only if
    the kind's name has `{vehicle}`. A placeholder in the name of the group kind and the
    same placeholder in the name of the kind get the same value.
    """
    placeholders = need_kind.placeholders
    vehicle = arm.vehicle if "vehicle" in placeholders else None
    # A kind with no `{fortificant}` gives one `FilledKind`, with no fortificant
    fortificants: Sequence[str | None]
    fortificants = arm.fortificants if "fortificant" in placeholders else (None,)
    return [FilledKind(need_kind, fortificant, vehicle) for fortificant in fortificants]


def _parse_file(
    display_path: str,
    contents: Any,
    allowed_contents: _AllowedContents,
    scope_for_name: dict[str, Scope],
    registry: StrategyRegistry,
    problems: ProblemCollector,
) -> dict[str, DataNeed]:
    """Check one file's data needs and fields, and build its `DataNeed`s.

    A top-level key of the file is the name of a data need that is not in a group, or
    the name of a group. A data need in a group is written under the `data_needs` of its
    group, so no top-level key has a dot.

    Parameters
    ----------
    display_path
        The file's path relative to the inputs directory, such as `nigeria/wheat.yaml`.
    contents
        The file's loaded contents: its top-level mapping, or None for an empty or missing
        file.
    allowed_contents
        The data needs and the groups that this file may hold. A key of the file that is
        not one of them is reported as unknown or misplaced. A data need here that an
        arm requires and that the file lacks is reported as missing.
    scope_for_name
        The scope of each top-level key that any file of the active arms may hold. A key
        of the file whose name has another scope is reported with the file it belongs in.
    registry
        Every compute strategy. A data need must name one of them.
    problems
        The collector that every problem found is added to.

    Returns
    -------
        The file's data needs that have no problems, by name. The name of a data need in
        a group is its full name, such as `consumption.share`.
    """
    if contents is None:
        contents = {}
    if not isinstance(contents, Mapping):
        problems.add(display_path, 1, f"{display_path} must be a mapping of data needs")
        return {}
    needs = {}
    # The data needs outside a group that are not found yet
    missing_non_group_names = set(allowed_contents.data_needs)
    # The groups that are not found yet
    missing_group_names = set(allowed_contents.groups)
    for raw_name, body in contents.items():
        name = str(raw_name)
        line = reader.get_key_line(contents, raw_name, 1)
        if "." in name:
            message = (
                f"'{name}' has a dot: a data need in a group goes under 'data_needs' of "
                "its group"
            )
            problems.add(display_path, line, message)
        elif name in allowed_contents.data_needs:
            missing_non_group_names.discard(name)
            need = _parse_non_group_need(
                display_path=display_path,
                name=name,
                filled_kind=allowed_contents.data_needs[name].filled_kind,
                body=body,
                line=line,
                registry=registry,
                problems=problems,
            )
            if need is not None:
                needs[name] = need
        elif name in allowed_contents.groups:
            missing_group_names.discard(name)
            needs.update(
                _parse_group(
                    display_path=display_path,
                    name=name,
                    body=body,
                    line=line,
                    allowed_data_needs=allowed_contents.groups[name],
                    registry=registry,
                    problems=problems,
                )
            )
        else:
            scope = scope_for_name.get(name)
            # A data need or a group of another scope belongs in the file of that scope
            if scope is not None and scope != Scope.from_path(display_path):
                message = f"'{name}' belongs in {scope.describe_file()}"
            # Every other key is not a data need or a group that the file may hold
            else:
                message = f"unknown data need '{name}'"
            problems.add(display_path, line, message)
    for name, allowed_data_need in allowed_contents.data_needs.items():
        if name in missing_non_group_names:
            _check_missing_data_need(
                display_path=display_path,
                name=name,
                allowed_data_need=allowed_data_need,
                line=1,
                problems=problems,
            )
    for group_name, allowed_data_needs in allowed_contents.groups.items():
        if group_name not in missing_group_names:
            continue
        for short_name, allowed_data_need in allowed_data_needs.items():
            _check_missing_data_need(
                display_path=display_path,
                name=f"{group_name}.{short_name}",
                allowed_data_need=allowed_data_need,
                line=1,
                problems=problems,
            )
    return needs


def _check_missing_data_need(
    display_path: str,
    name: str,
    allowed_data_need: _AllowedDataNeed,
    line: int,
    problems: ProblemCollector,
) -> None:
    """Add a problem at `line` if an arm requires a data need that the file lacks.

    `name` is the name of the data need, which is its full name if it is in a group.
    """
    if not allowed_data_need.requiring_arms:
        return
    arm_names = ", ".join(
        f"{arm.location} {arm.vehicle}" for arm in allowed_data_need.requiring_arms
    )
    problems.add(display_path, line, f"missing data need '{name}', required for {arm_names}")


def _parse_group(
    display_path: str,
    name: str,
    body: Any,
    line: int,
    allowed_data_needs: dict[str, _AllowedDataNeed],
    registry: StrategyRegistry,
    problems: ProblemCollector,
) -> dict[str, DataNeed]:
    """Check one group, and build a DataNeed for each data need under its `data_needs`.

    Parameters
    ----------
    display_path
        The file's path relative to the inputs directory, such as `nigeria/wheat.yaml`.
    name
        The group's top-level key, such as `consumption`.
    body
        The group's content as loaded.
    line
        The line of the group's key.
    allowed_data_needs
        Each data need that the group may hold, by short name, such as `share`.
    registry
        Every compute strategy. Each data need must name one of them.
    problems
        The collector that every problem found is added to.

    Returns
    -------
        The data needs of the group that have no problems, by full name, such as
        `consumption.share`. Empty if the group itself has a problem.

    Notes
    -----
    The sources of the group are checked once, so a problem in a source is reported once,
    however many data needs use the source.

    A data need that has a problem is left out, and the other data needs of the group
    are still built.
    """
    # A group must be a mapping of fields
    if not isinstance(body, Mapping):
        problems.add(display_path, line, f"group '{name}' must be a mapping of fields")
        return {}
    fields_are_valid = validation.check_group_fields(
        display_path=display_path,
        name=name,
        body=body,
        line=line,
        problems=problems,
    )
    if not fields_are_valid:
        return {}
    # The sources are checked once, so a problem in a source is added once. The group
    # holds them, and every data need of the group holds the group
    sources, invalid_source_names = _parse_sources(
        raw_sources=body["sources"],
        line=line,
        display_path=display_path,
        problems=problems,
    )
    group = DataNeedGroup.from_fields(
        name=name, fields=body, sources=sources, path=display_path, line=line
    )
    raw_needs = body["data_needs"]
    for short_name, allowed_data_need in allowed_data_needs.items():
        if short_name not in raw_needs:
            _check_missing_data_need(
                display_path=display_path,
                name=f"{name}.{short_name}",
                allowed_data_need=allowed_data_need,
                line=line,
                problems=problems,
            )
    needs = {}
    for raw_short_name, need_body in raw_needs.items():
        short_name = str(raw_short_name)
        full_name = f"{name}.{short_name}"
        need_line = reader.get_key_line(raw_needs, raw_short_name, line)
        # Each key under `data_needs` must be the short name of a data need that the
        # group may hold
        if short_name not in allowed_data_needs:
            problems.add(display_path, need_line, f"unknown data need '{full_name}'")
            continue
        fields_are_valid = validation.check_need_fields(
            display_path=display_path,
            name=full_name,
            body=need_body,
            line=need_line,
            problems=problems,
            group=group,
        )
        if not fields_are_valid:
            continue
        strategy_is_valid = validation.check_strategy(
            display_path=display_path,
            body=need_body,
            line=need_line,
            registry=registry,
            problems=problems,
        )
        if not strategy_is_valid:
            continue
        need = _build_need(
            display_path=display_path,
            name=full_name,
            filled_kind=allowed_data_needs[short_name].filled_kind,
            body=need_body,
            line=need_line,
            sources=sources,
            invalid_source_names=invalid_source_names,
            registry=registry,
            problems=problems,
            group=group,
        )
        if need is not None:
            needs[full_name] = need
    return needs


def _parse_non_group_need(
    display_path: str,
    name: str,
    filled_kind: FilledKind,
    body: Any,
    line: int,
    registry: StrategyRegistry,
    problems: ProblemCollector,
) -> DataNeed | None:
    """Check one data need's fields, sources and references, and build its DataNeed.

    This is for a data need that is not in a group. `_parse_group` parses the data
    needs of a group. If the data need has a problem, add it and return None.

    `name` is the data need's top-level key. `filled_kind` gives its kind, and the
    fortificant and the vehicle that fill the kind's name.
    """
    if not isinstance(body, Mapping):
        problems.add(display_path, line, f"data need '{name}' must be a mapping of fields")
        return None
    fields_are_valid = validation.check_need_fields(
        display_path=display_path,
        name=name,
        body=body,
        line=line,
        problems=problems,
    )
    if not fields_are_valid:
        return None
    strategy_is_valid = validation.check_strategy(
        display_path=display_path,
        body=body,
        line=line,
        registry=registry,
        problems=problems,
    )
    if not strategy_is_valid:
        return None
    sources, invalid_source_names = _parse_sources(
        raw_sources=body["sources"],
        line=line,
        display_path=display_path,
        problems=problems,
    )
    return _build_need(
        display_path=display_path,
        name=name,
        filled_kind=filled_kind,
        body=body,
        line=line,
        sources=sources,
        invalid_source_names=invalid_source_names,
        registry=registry,
        problems=problems,
    )


def _build_need(
    display_path: str,
    name: str,
    filled_kind: FilledKind,
    body: Mapping[Any, Any],
    line: int,
    sources: dict[str, Source],
    invalid_source_names: set[str],
    registry: StrategyRegistry,
    problems: ProblemCollector,
    group: DataNeedGroup | None = None,
) -> DataNeed | None:
    """Check one data need's parameters against its sources, and build its DataNeed.

    `body` is the data need's mapping as loaded, whose fields and compute strategy have
    been checked, and `line` is the line of the data need's key. `sources` is the sources
    that have no problems, by name, and `invalid_source_names` is the names of the other
    sources, as `_parse_sources` returns them.

    `name` is the data need's name as written in the YAML, which is its full name if it
    is in a group. Every problem names the data need by it. `filled_kind` gives the
    data need's kind, and the fortificant and the vehicle that fill the kind's name.

    `group` is the data need's group, or None for a data need that is not in a group.

    If the parameters have a problem, add it and return None. Also return None if one of
    the sources has a problem, which `_parse_sources` has added.
    """
    count = problems.count
    validation.check_parameters(
        display_path=display_path,
        need_name=name,
        need_kind=filled_kind.kind,
        parameters=body["parameters"],
        parameters_line=reader.get_key_line(body, "parameters", line),
        sources=sources,
        invalid_source_names=invalid_source_names,
        strategy=registry.get_strategy(body["compute_strategy"]),
        problems=problems,
    )
    # A data need is built only if its parameters and every source have no problems
    if problems.count != count or invalid_source_names:
        return None
    return DataNeed.from_fields(
        kind=filled_kind.kind,
        fields=body,
        # A data need in a group reads its sources from the group
        sources=None if group is not None else sources,
        path=display_path,
        line=line,
        group=group,
        fortificant=filled_kind.fortificant,
        vehicle=filled_kind.vehicle,
    )


def _parse_sources(
    raw_sources: Mapping[Any, Any],
    line: int,
    display_path: str,
    problems: ProblemCollector,
) -> tuple[dict[str, Source], set[str]]:
    """Check each source of a data need or of a group and build its Source.

    `raw_sources` is the `sources` field as loaded, and `line` is the line of the key of
    the data need or of the group. Return the sources that have no problems, by name, and
    the names of the sources that have problems.
    """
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
        if source is not None:
            sources[source_name] = source
        else:
            invalid_source_names.add(source_name)
    return sources, invalid_source_names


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
    source_is_valid = validation.check_source(
        name=name,
        body=body,
        line=line,
        display_path=display_path,
        problems=problems,
    )
    if not source_is_valid:
        return None
    return Source.from_fields(name, body, line)
