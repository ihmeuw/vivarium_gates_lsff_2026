"""Resolve a data need's parameters into long tables the strategy registry accepts."""

import dataclasses
import pathlib
from typing import Any, Sequence

import pandas as pd

from lsff_utils.data_prep.inputs.errors import Problem
from lsff_utils.data_prep.inputs.model import DataNeed
from lsff_utils.data_prep.inputs.spec import Arm, DataNeedSpec
from lsff_utils.data_prep.strategies import StrategyRegistry

QUINTILES = ("1", "2", "3", "4", "5", "total")
SEXES = ("female", "male")
CONVERSIONS = {("%", "proportion"): 0.01, ("ppm", "mcg/g"): 1.0, ("g/dL", "g/L"): 10.0}


@dataclasses.dataclass(frozen=True)
class ResolvedNeed:
    name: str
    compute_strategy: str
    parameters: dict[str, pd.DataFrame]
    path: str
    line: int


@dataclasses.dataclass(frozen=True)
class Context:
    inputs_dir: pathlib.Path
    display_path: str
    arm: Arm | None
    scenarios: tuple[str, ...]


def resolve_value(value: Any, scenarios: Sequence[str]) -> pd.DataFrame:
    """[stub] Implement in Phase 2."""
    raise NotImplementedError


def resolve_file(inputs_dir: pathlib.Path, relative_path: str) -> pd.DataFrame:
    """[stub] Implement in Phase 2."""
    raise NotImplementedError


def convert_units(table: pd.DataFrame, given: str | None, expected: str) -> pd.DataFrame:
    """[stub] Implement in Phase 2."""
    raise NotImplementedError


def check_range(table: pd.DataFrame, unit: str) -> None:
    """[stub] Implement in Phase 2."""
    raise NotImplementedError


def broadcast(tables: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """[stub] Implement in Phase 2."""
    raise NotImplementedError


def resolve_need(
    need: DataNeed, need_spec: DataNeedSpec, registry: StrategyRegistry, context: Context
) -> tuple[ResolvedNeed | None, list[Problem]]:
    """[stub] Implement in Phase 2."""
    raise NotImplementedError
