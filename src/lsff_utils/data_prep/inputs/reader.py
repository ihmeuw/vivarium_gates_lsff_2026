"""Read one YAML inputs file, keeping the line of every key."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import yaml

from lsff_utils.data_prep.inputs import layout
from lsff_utils.data_prep.inputs.errors import ProblemCollector

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Any, Sequence

    from lsff_utils.data_prep.inputs.arms import Arm


class LineMapping(dict):  # type: ignore[type-arg]
    """A YAML mapping that also records the 1-based line of each key."""

    def __init__(self) -> None:
        """An empty mapping with no lines recorded."""
        super().__init__()
        self.lines: dict[Any, int] = {}


def get_key_line(mapping: Any, key: Any, default: int) -> int:
    """The 1-based line of a key in a loaded mapping, or `default` if it has none."""
    return getattr(mapping, "lines", {}).get(key, default)


class _RefusedYAMLError(yaml.MarkedYAMLError):
    """Valid YAML that the inputs refuse: a duplicate key, an alias or a merge key."""


class _Loader(yaml.SafeLoader):
    """A safe loader that builds LineMappings, refuses aliases and reads `1e-3` as a float.

    Aliases (`*name`) and merge keys (`<<`) are refused so that each data need is written
    out in full, and a change to one value shows in the YAML diff of every data need it
    changes.
    """

    def compose_node(self, parent: yaml.Node | None, index: Any) -> yaml.Node:
        """Compose the next node, refusing an alias."""
        if self.check_event(yaml.AliasEvent):
            event = self.peek_event()
            raise _RefusedYAMLError(
                problem=f"aliases (*{event.anchor}) are not allowed; write the values out",
                problem_mark=event.start_mark,
            )
        return super().compose_node(parent, index)


_MERGE_TAG = "tag:yaml.org,2002:merge"


def _construct_mapping(loader: _Loader, node: yaml.MappingNode) -> LineMapping:
    """Build a LineMapping from a YAML mapping, refusing duplicate keys and merge keys."""
    mapping = LineMapping()
    for key_node, value_node in node.value:
        if key_node.tag == _MERGE_TAG:
            raise _RefusedYAMLError(
                problem="merge keys (<<) are not allowed; write the fields out",
                problem_mark=key_node.start_mark,
            )
        key = loader.construct_object(key_node, deep=True)
        if key in mapping:
            raise _RefusedYAMLError(
                problem=f"duplicate key '{key}', also at line {mapping.lines[key]}",
                problem_mark=key_node.start_mark,
            )
        mapping[key] = loader.construct_object(value_node, deep=True)
        mapping.lines[key] = key_node.start_mark.line + 1
    return mapping


_Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)
# PyYAML follows YAML 1.1, which reads 1e-3 and 2.5e3 as strings
_Loader.add_implicit_resolver(
    "tag:yaml.org,2002:float",
    re.compile(r"^[-+]?[0-9][0-9_]*(?:\.[0-9_]*)?[eE][-+]?[0-9]+$"),
    list("-+0123456789"),
)


def read_files(inputs_dir: Path, active_arms: Sequence[Arm]) -> dict[str, Any]:
    """Read the active arms' inputs files by path.

    Raise one InputError with every missing arm file and every file that is not valid YAML.
    """
    arm_for_file = {arm.file: arm for arm in active_arms}
    contents_by_path: dict[str, Any] = {}
    with ProblemCollector() as problems:
        for display_path in sorted(_list_arm_files(active_arms)):
            path = inputs_dir / display_path
            if not path.is_file():
                arm = arm_for_file.get(display_path)
                if arm is None:
                    # Optional; read like an empty file
                    contents_by_path[display_path] = None
                else:
                    message = (
                        f"{display_path} does not exist; it is required for arm "
                        f"{arm.location} {arm.vehicle}"
                    )
                    problems.add(display_path, 1, message)
                continue
            contents_by_path[display_path] = _read_yaml(path, display_path, problems)
    return contents_by_path


def _list_arm_files(arms: Sequence[Arm]) -> set[str]:
    """`global.yaml`, plus the arm file and `location.yaml` of each arm."""
    files = {layout.GLOBAL_FILE}
    for arm in arms:
        files |= {arm.file, arm.location_file}
    return files


def _read_yaml(path: Path, display_path: str, problems: ProblemCollector) -> Any:
    """Return the file's contents, with every mapping a LineMapping.

    If the file cannot be read or is not valid YAML, add a problem and return None.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        problems.add(display_path, 1, f"{display_path} could not be read: {error}")
        return None
    try:
        return yaml.load(text, Loader=_Loader)
    except _RefusedYAMLError as error:
        problems.add(display_path, _get_error_line(error), str(error.problem))
    except yaml.MarkedYAMLError as error:
        detail = error.problem or error.context or "parse error"
        message = f"{display_path} is not valid YAML: {detail}"
        problems.add(display_path, _get_error_line(error), message)
    except (yaml.YAMLError, ValueError, TypeError) as error:
        problems.add(display_path, 1, f"{display_path} is not valid YAML: {error}")
    return None


def _get_error_line(error: yaml.MarkedYAMLError) -> int:
    """The 1-based line a YAML error points at, or 1 if it has none."""
    mark = error.problem_mark or error.context_mark
    return mark.line + 1 if mark is not None else 1
