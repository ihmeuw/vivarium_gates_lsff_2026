"""Read one YAML inputs file, keeping the line of every key."""

import pathlib
import re
from typing import Any, Sequence

import yaml

from lsff_utils.data_prep.inputs import spec
from lsff_utils.data_prep.inputs.errors import Problem
from lsff_utils.data_prep.inputs.spec import Arm


class LineMapping(dict):  # type: ignore[type-arg]
    """A YAML mapping that also records the 1-based line of each key."""

    def __init__(self) -> None:
        """An empty mapping with no lines recorded."""
        super().__init__()
        self.lines: dict[Any, int] = {}


class _DuplicateKeyError(yaml.MarkedYAMLError):
    """A mapping in the file has the same key twice."""


class _Loader(yaml.SafeLoader):
    """A safe loader that builds LineMappings and reads `1e-3` as a float."""


def _construct_mapping(loader: _Loader, node: yaml.MappingNode) -> LineMapping:
    """Build a LineMapping from a YAML mapping, refusing duplicate keys."""
    loader.flatten_mapping(node)
    mapping = LineMapping()
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=True)
        if key in mapping:
            raise _DuplicateKeyError(
                problem=f"duplicate key '{key}'", problem_mark=key_node.start_mark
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


def _get_error_line(error: yaml.MarkedYAMLError) -> int:
    """The 1-based line a YAML error points at, or 1 if it has none."""
    mark = error.problem_mark or error.context_mark
    return mark.line + 1 if mark is not None else 1


def read_yaml(path: pathlib.Path, display_path: str) -> tuple[Any, list[Problem]]:
    """The file's contents, with every mapping a LineMapping, or the problems reading it."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        return None, [Problem(display_path, 1, f"{display_path} could not be read: {error}")]
    try:
        return yaml.load(text, Loader=_Loader), []
    except _DuplicateKeyError as error:
        return None, [Problem(display_path, _get_error_line(error), str(error.problem))]
    except yaml.MarkedYAMLError as error:
        detail = error.problem or error.context or "parse error"
        return None, [
            Problem(
                display_path,
                _get_error_line(error),
                f"{display_path} is not valid YAML: {detail}",
            )
        ]
    except (yaml.YAMLError, ValueError, TypeError) as error:
        return None, [Problem(display_path, 1, f"{display_path} is not valid YAML: {error}")]


def _list_arm_files(arms: Sequence[Arm]) -> set[str]:
    """`global.yaml`, plus the arm file and `location.yaml` of each arm."""
    files = {spec.GLOBAL_FILE}
    for arm in arms:
        files |= {
            spec.get_arm_file(arm.location, arm.vehicle),
            spec.get_location_file(arm.location),
        }
    return files


def read_files(
    inputs_dir: pathlib.Path, arms: Sequence[Arm]
) -> tuple[dict[str, Any], list[Problem]]:
    """Read the active arms' inputs files by path, and report missing and stray files."""
    found = sorted(
        path.relative_to(inputs_dir).as_posix() for path in inputs_dir.rglob("*.yaml")
    )
    allowed = _list_arm_files(arms)
    problems = [
        Problem(display_path, 1, f"{display_path} is not the file of any configured arm")
        for display_path in found
        if display_path not in allowed and not display_path.startswith(f"{spec.DATA_DIR}/")
    ]

    active_arms = [arm for arm in arms if arm.is_active()]
    arm_for_file = {spec.get_arm_file(arm.location, arm.vehicle): arm for arm in active_arms}
    inputs_files: dict[str, Any] = {}
    for display_path in sorted(_list_arm_files(active_arms)):
        path = inputs_dir / display_path
        if not path.is_file():
            arm = arm_for_file.get(display_path)
            if arm is None:
                inputs_files[display_path] = None  # optional; read like an empty file
            else:
                message = (
                    f"{display_path} does not exist; it is required for arm "
                    f"{arm.location} {arm.vehicle}"
                )
                problems.append(Problem(display_path, 1, message))
            continue
        inputs_file, read_problems = read_yaml(path, display_path)
        problems.extend(read_problems)
        if not read_problems:
            inputs_files[display_path] = inputs_file
    return inputs_files, problems
