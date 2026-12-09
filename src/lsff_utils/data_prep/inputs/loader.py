"""Load, check and resolve every YAML inputs file for the configured arms."""

from pathlib import Path
from typing import Sequence

from lsff_utils import config_utils
from lsff_utils.data_prep.inputs import arms, data_need, parser, reader, resolve
from lsff_utils.data_prep.inputs.arms import Arm
from lsff_utils.data_prep.inputs.data_need import ResolvedNeed
from lsff_utils.data_prep.strategies import StrategyRegistry

ArmInputs = dict[tuple[str, str], dict[str, ResolvedNeed]]


def load_inputs(inputs_dir: Path) -> ArmInputs:
    """Each active arm's resolved data needs.

    Loading runs in three stages: read the files, parse them, then resolve the data needs.
    Each stage checks everything it covers, and raises one InputError with all of its
    problems before the next stage starts.
    """
    active_arms = [arm for arm in get_configured_arms() if arm.is_active()]
    registry = StrategyRegistry()

    contents_by_path = reader.read_files(inputs_dir, active_arms)
    parsed = parser.parse_files(contents_by_path, active_arms, registry)
    resolved = resolve.resolve_needs(parsed, registry, inputs_dir, active_arms)
    return _build_arm_inputs(active_arms, resolved)


def _build_arm_inputs(
    active_arms: Sequence[Arm], resolved: dict[str, dict[str, ResolvedNeed]]
) -> ArmInputs:
    """Each arm's resolved data needs, from its arm file, location.yaml and global.yaml."""
    arm_inputs_by_arm: ArmInputs = {}
    for arm in active_arms:
        arm_inputs: dict[str, ResolvedNeed] = {}
        for display_path in (arm.file, arm.location_file, data_need.GLOBAL_FILE):
            arm_inputs.update(resolved[display_path])
        arm_inputs_by_arm[(arm.location, arm.vehicle)] = arm_inputs
    return arm_inputs_by_arm


def get_configured_arms() -> list[Arm]:
    """One Arm per location and vehicle in the arm list, including `none` arms."""
    config = config_utils.get_config()
    location_fortificant_vehicles = config_utils.get_location_fortificant_vehicles()
    scenarios_by_arm = {
        (row.location, row.vehicle): config_utils.get_intervention_scenarios(
            row.location, row.vehicle, config
        )
        for row in location_fortificant_vehicles.itertuples(index=False)
    }
    return arms.build_arms(
        location_fortificant_vehicles, config["all_fortificants"], scenarios_by_arm
    )
