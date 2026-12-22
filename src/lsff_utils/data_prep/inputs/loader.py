"""Load, check and resolve every YAML inputs file for the configured arms."""

from __future__ import annotations

from typing import TYPE_CHECKING

from lsff_utils import config_utils
from lsff_utils.data_prep import arms, layout
from lsff_utils.data_prep.inputs import parser, reader, resolve
from lsff_utils.data_prep.inputs.input_data_need import InputDataNeed

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Sequence

    from lsff_utils.data_prep.arms import Arm

ArmInputs = dict[tuple[str, str], dict[str, InputDataNeed]]


def load_inputs(inputs_dir: Path, extracts_dir: Path) -> ArmInputs:
    """Each active arm's resolved data needs.

    `extracts_dir` holds the extracts that lookup sources such as `gates_foundation` read.

    Loading runs in three stages: read the files, parse them, then resolve the data needs.
    Each stage checks everything it covers, and raises one InputError with all of its
    problems before the next stage starts.
    """
    active_arms = [arm for arm in get_configured_arms() if arm.is_active()]

    contents_by_path = reader.read_files(inputs_dir, active_arms)
    needs_by_path = parser.parse_files(contents_by_path, active_arms)
    resolve.resolve_data_needs(needs_by_path, inputs_dir, extracts_dir)
    return _build_arm_inputs(active_arms, needs_by_path)


def get_configured_arms() -> list[Arm]:
    """One Arm per location and vehicle in the arm list, including `none` arms."""
    return arms.build_arms(
        config_utils.get_location_fortificant_vehicle_intervention_scenarios()
    )


def _build_arm_inputs(
    active_arms: Sequence[Arm], needs_by_path: dict[str, dict[str, InputDataNeed]]
) -> ArmInputs:
    """Each arm's resolved data needs, from its arm file, location.yaml and global.yaml."""
    arm_inputs_by_arm: ArmInputs = {}
    for arm in active_arms:
        arm_inputs: dict[str, InputDataNeed] = {}
        for display_path in (arm.file, arm.location_file, layout.GLOBAL_FILE):
            arm_inputs.update(needs_by_path[display_path])
        arm_inputs_by_arm[(arm.location, arm.vehicle)] = arm_inputs
    return arm_inputs_by_arm
