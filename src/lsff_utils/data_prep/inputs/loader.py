"""Load, check and resolve every YAML inputs file for the configured arms."""

from collections import defaultdict
from pathlib import Path
from typing import Sequence

from lsff_utils import config_utils
from lsff_utils.data_prep.inputs import model, reader, resolve, spec
from lsff_utils.data_prep.inputs.resolve import ResolvedNeed
from lsff_utils.data_prep.inputs.spec import Arm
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
    parsed = model.parse_files(contents_by_path, active_arms, registry.strategies)
    resolved = resolve.resolve_needs(parsed, registry.strategies, inputs_dir, active_arms)
    return _build_arm_inputs(active_arms, resolved)


def _build_arm_inputs(
    arms: Sequence[Arm], resolved: dict[str, dict[str, ResolvedNeed]]
) -> ArmInputs:
    """Each arm's resolved data needs, from its arm file, location.yaml and global.yaml."""
    arm_inputs_by_arm: ArmInputs = {}
    for arm in arms:
        arm_inputs: dict[str, ResolvedNeed] = {}
        for display_path in (
            spec.get_arm_file(arm.location, arm.vehicle),
            spec.get_location_file(arm.location),
            spec.GLOBAL_FILE,
        ):
            arm_inputs.update(resolved[display_path])
        arm_inputs_by_arm[(arm.location, arm.vehicle)] = arm_inputs
    return arm_inputs_by_arm


def get_configured_arms() -> list[Arm]:
    """One Arm per location and vehicle in the arm list, including `none` arms."""
    config = config_utils.get_config()
    location_fortificant_vehicles = config_utils.get_location_fortificant_vehicles()
    fortificants_by_arm: defaultdict[tuple[str, str], list[str]] = defaultdict(list)
    run_through_by_arm: dict[tuple[str, str], str] = {}
    for row in location_fortificant_vehicles.itertuples(index=False):
        key = (row.location, row.vehicle)
        if row.fortificant == "all":
            fortificants_by_arm[key].extend(config["all_fortificants"])
        else:
            fortificants_by_arm[key].append(row.fortificant)
        run_through_by_arm[key] = row.run_through
    return [
        Arm(
            location=location,
            vehicle=vehicle,
            # Dedupe and sort: a fortificant can be in two rows, by name and in "all"
            fortificants=tuple(sorted(set(fortificants))),
            scenarios=tuple(
                config_utils.get_intervention_scenarios(location, vehicle, config)
            ),
            run_through=run_through_by_arm[(location, vehicle)],
        )
        for (location, vehicle), fortificants in fortificants_by_arm.items()
    ]
