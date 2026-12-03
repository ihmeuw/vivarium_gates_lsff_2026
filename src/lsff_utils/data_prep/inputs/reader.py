"""Read one YAML inputs file, keeping line numbers."""

import pathlib
from typing import Any

from lsff_utils.data_prep.inputs.errors import Problem


def read_yaml(path: pathlib.Path, display_path: str) -> tuple[Any, list[Problem]]:
    """[stub] Implement in Phase 2."""
    raise NotImplementedError
