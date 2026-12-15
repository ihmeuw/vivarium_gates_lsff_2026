"""Parse each inputs file: check its data needs and fields, and build its DataNeeds."""

from __future__ import annotations

import dataclasses
import itertools
from collections import defaultdict
from collections.abc import Mapping
from typing import TYPE_CHECKING

from lsff_utils.data_prep.inputs import data_need, reader, validation
from lsff_utils.data_prep.inputs.data_need import DataNeed, Source
from lsff_utils.data_prep.inputs.errors import ProblemCollector
from lsff_utils.data_prep.inputs.layout import Scope
from lsff_utils.data_prep.strategies import StrategyRegistry

if TYPE_CHECKING:
    from typing import Any, Sequence

    from lsff_utils.data_prep.inputs.arms import Arm
    from lsff_utils.data_prep.inputs.data_need import DataNeedKind


@dataclasses.dataclass(frozen=True)
class _AllowedDataNeed:
    """A data need that one inputs file may hold: what is known before the file is read."""

    name: str
    """The filled-in name, such as `iron_baseline_coverage`."""
    kind: DataNeedKind
    """The kind that gives the name, such as `{fortificant}_baseline_coverage`."""
    requiring_arms: list[Arm] = dataclasses.field(default_factory=list)
    """The arms that require a data need of this name in the file. Empty if none does."""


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
        need name is the top-level key written in that file, such as `consumption` or
        `iron_baseline_concentration`. Every path in `contents_by_path` has an entry,
        which is empty for a file with no data needs.

    Raises
    ------
    InputError
        With every problem found: unknown or misplaced data needs, bad fields, unknown
        compute strategies, problems in the sources, parameters whose names, references or
        units do not fit, and data needs that an arm requires but its file lacks.
    """
    registry = StrategyRegistry()
    allowed_data_needs_by_path = _build_allowed_data_needs(
        data_need.DATA_NEED_KINDS, active_arms
    )
    scope_for_name = {
        name: allowed_data_need.kind.scope
        for allowed_data_needs in allowed_data_needs_by_path.values()
        for name, allowed_data_need in allowed_data_needs.items()
    }
    parsed = {}
    with ProblemCollector() as problems:
        for display_path, contents in contents_by_path.items():
            parsed[display_path] = _parse_file(
                display_path=display_path,
                contents=contents,
                allowed_data_needs=allowed_data_needs_by_path[display_path],
                scope_for_name=scope_for_name,
                registry=registry,
                problems=problems,
            )
    return parsed


def _build_allowed_data_needs(
    kinds: Sequence[DataNeedKind], arms: Sequence[Arm]
) -> defaultdict[str, dict[str, _AllowedDataNeed]]:
    """Return the data needs that each inputs file may hold, by name.

    A kind's name can contain `{fortificant}` and `{vehicle}`. For each arm, these are
    replaced with the arm's fortificants and vehicle. For a wheat arm with iron and folate:

    - `fortifiability` stays `fortifiability`.
    - `{fortificant}_baseline_coverage` becomes `iron_baseline_coverage` and
      `folate_baseline_coverage`.
    - `{vehicle}_hb_effect` becomes `wheat_hb_effect`.

    Each name goes in the file for its kind's scope. Arms share `global.yaml` and their
    location file, so those files get the names of every arm.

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
        The allowed data needs of each file, as `{path: {data need name: _AllowedDataNeed}}`.
        The path is relative to the inputs directory, such as `nigeria/wheat.yaml`. A file
        that may hold no data needs is not a key, and looking it up gives an empty dict.
    """
    allowed_data_needs_by_path: defaultdict[str, dict[str, _AllowedDataNeed]]
    allowed_data_needs_by_path = defaultdict(dict)
    for arm in arms:
        for need_kind in kinds:
            path = arm.get_file(need_kind.scope)
            allowed_data_needs = allowed_data_needs_by_path[path]
            for name in _get_names_for_arm(need_kind, arm):
                if name not in allowed_data_needs:
                    allowed_data_needs[name] = _AllowedDataNeed(name, need_kind)
                if need_kind.required(arm):
                    allowed_data_needs[name].requiring_arms.append(arm)
    return allowed_data_needs_by_path


def _get_names_for_arm(need_kind: DataNeedKind, arm: Arm) -> list[str]:
    """The concrete data need names a kind gives for one arm."""
    fortificants = arm.fortificants if "{fortificant}" in need_kind.name else ("",)
    vehicles = (arm.vehicle,) if "{vehicle}" in need_kind.name else ("",)
    return [
        need_kind.name.replace("{fortificant}", fortificant).replace("{vehicle}", vehicle)
        for fortificant, vehicle in itertools.product(fortificants, vehicles)
    ]


def _parse_file(
    display_path: str,
    contents: Any,
    allowed_data_needs: dict[str, _AllowedDataNeed],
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
    allowed_data_needs
        Each data need that this file may hold, by name. A key of the file that is not a
        name here is reported as unknown or misplaced. A name here that an arm requires
        and that is not a key of the file is reported as missing.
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
        if name not in allowed_data_needs:
            scope = scope_for_name.get(name)
            if scope is not None and scope != Scope.from_path(display_path):
                message = f"'{name}' belongs in {scope.describe_file()}"
            else:
                message = f"unknown data need '{name}'"
            problems.add(display_path, line, message)
            continue
        need = _parse_need(
            display_path, name, allowed_data_needs[name].kind, body, line, registry, problems
        )
        if need is not None:
            needs[name] = need
    # Compare with the keys written in the file, not with the data needs that parsed, so
    # a data need with a bad field is reported once, for its field, and not also as missing
    written = {str(raw_name) for raw_name in contents}
    for name, allowed_data_need in allowed_data_needs.items():
        if allowed_data_need.requiring_arms and name not in written:
            arm_names = ", ".join(
                f"{arm.location} {arm.vehicle}" for arm in allowed_data_need.requiring_arms
            )
            message = f"missing data need '{name}', required for {arm_names}"
            problems.add(display_path, 1, message)
    return needs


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
    count = problems.count
    sources, invalid_source_names = _parse_sources(
        raw_sources=body["sources"],
        line=line,
        display_path=display_path,
        problems=problems,
    )
    validation.check_parameters(
        display_path=display_path,
        need_name=name,
        need_kind=need_kind,
        parameters=body["parameters"],
        parameters_line=reader.get_key_line(body, "parameters", line),
        sources=sources,
        invalid_source_names=invalid_source_names,
        strategy=registry.get_strategy(body["compute_strategy"]),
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


def _parse_sources(
    raw_sources: Mapping[Any, Any],
    line: int,
    display_path: str,
    problems: ProblemCollector,
) -> tuple[dict[str, Source], set[str]]:
    """Check each source of a data need and build its Source.

    `raw_sources` is the data need's `sources` field as loaded, and `line` is the line of
    the data need's key. Return the sources that have no problems, by name, and the names
    of the sources that have problems.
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
