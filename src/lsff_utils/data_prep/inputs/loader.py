"""Load, check and resolve every YAML inputs file for the configured arms."""

from pathlib import Path
from typing import Sequence

from lsff_utils import config_utils
from lsff_utils.data_prep.inputs import arms, layout, parser, reader, resolve
from lsff_utils.data_prep.inputs.arms import Arm
from lsff_utils.data_prep.inputs.data_need import DataNeed
from lsff_utils.data_prep.strategies import StrategyRegistry

ArmInputs = dict[tuple[str, str], dict[str, DataNeed]]


def load_inputs(inputs_dir: Path) -> ArmInputs:
    """Each active arm's resolved data needs.

    Loading runs in three stages: read the files, parse them, then resolve the data needs.
    Each stage checks everything it covers, and raises one InputError with all of its
    problems before the next stage starts.
    """
    active_arms = [arm for arm in _get_configured_arms() if arm.is_active()]
    registry = StrategyRegistry()

    contents_by_path = reader.read_files(inputs_dir, active_arms)
    needs_by_path = parser.parse_files(contents_by_path, active_arms, registry)
    resolve.resolve_data_needs(needs_by_path, registry, inputs_dir, active_arms)
    return _build_arm_inputs(active_arms, needs_by_path)


def _build_arm_inputs(
    active_arms: Sequence[Arm], needs_by_path: dict[str, dict[str, DataNeed]]
) -> ArmInputs:
    """Each arm's resolved data needs, from its arm file, location.yaml and global.yaml."""
    arm_inputs_by_arm: ArmInputs = {}
    for arm in active_arms:
        arm_inputs: dict[str, DataNeed] = {}
        for display_path in (arm.file, arm.location_file, layout.GLOBAL_FILE):
            arm_inputs.update(needs_by_path[display_path])
        arm_inputs_by_arm[(arm.location, arm.vehicle)] = arm_inputs
    return arm_inputs_by_arm


def _get_configured_arms() -> list[Arm]:
    """One Arm per location and vehicle in the arm list, including `none` arms."""
    return arms.build_arms(
        config_utils.get_location_fortificant_vehicle_intervention_scenarios()
    )
