"""The data needs spec: every data need the YAML inputs may hold, and which arms need it."""

import dataclasses
from typing import Callable, Sequence

DIMENSIONS = frozenset({"wealth_quintile", "sex", "scenario", "age_group"})
LEVELS = ("arm", "location", "global")


@dataclasses.dataclass(frozen=True)
class Arm:
    location: str
    vehicle: str
    fortificants: tuple[str, ...]
    scenarios: tuple[str, ...]
    run_through: str = "data_prep"


@dataclasses.dataclass(frozen=True)
class DataNeedSpec:
    name: str
    level: str
    values: dict[str, str]
    dimensions: frozenset[str]
    required: Callable[[Arm], bool]


@dataclasses.dataclass(frozen=True)
class ExpectedNeed:
    name: str
    spec: DataNeedSpec
    required: bool


SPEC: list[DataNeedSpec] = []


def expand_spec(
    spec: Sequence[DataNeedSpec], arms: Sequence[Arm]
) -> dict[str, dict[str, ExpectedNeed]]:
    """[stub] Implement in Phase 2."""
    raise NotImplementedError
