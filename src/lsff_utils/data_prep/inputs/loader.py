"""Load, check and resolve every YAML inputs file for the configured arms."""

import dataclasses
import pathlib
from typing import Sequence

from lsff_utils.data_prep.inputs.resolve import ResolvedNeed
from lsff_utils.data_prep.inputs.spec import Arm, DataNeedSpec
from lsff_utils.data_prep.strategies import StrategyRegistry


@dataclasses.dataclass(frozen=True)
class Inputs:
    arms: dict[tuple[str, str], dict[str, ResolvedNeed]]
    locations: dict[str, dict[str, ResolvedNeed]]
    shared: dict[str, ResolvedNeed]


def load_inputs(
    inputs_dir: pathlib.Path,
    arms: Sequence[Arm],
    *,
    spec: Sequence[DataNeedSpec] | None = None,
    registry: StrategyRegistry | None = None,
) -> Inputs:
    """[stub] Implement in Phase 2."""
    raise NotImplementedError


def configured_arms() -> list[Arm]:
    """[stub] Implement in Phase 2."""
    raise NotImplementedError
