"""Data needs and sources as written in the YAML, with their line numbers."""

import dataclasses
from typing import Any

from lsff_utils.data_prep.inputs.errors import Problem
from lsff_utils.data_prep.inputs.spec import ExpectedNeed

SOURCE_KINDS = ("value", "file", "gates_foundation", "lit", "hces", "dhs")


@dataclasses.dataclass(frozen=True)
class Source:
    name: str
    fields: dict[str, Any]
    line: int


@dataclasses.dataclass(frozen=True)
class DataNeed:
    name: str
    fields: dict[str, Any]
    parameters: dict[str, str]
    parameter_lines: dict[str, int]
    sources: dict[str, Source]
    path: str
    line: int


def parse_file(
    display_path: str,
    document: Any,
    expected: dict[str, ExpectedNeed],
    file_for_name: dict[str, str],
) -> tuple[dict[str, DataNeed], list[Problem]]:
    """[stub] Implement in Phase 2."""
    raise NotImplementedError
