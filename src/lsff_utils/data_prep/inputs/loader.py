"""Load, check and resolve every YAML inputs file for the configured arms."""

import pathlib
from collections import defaultdict
from typing import Sequence

from lsff_utils import config_utils
from lsff_utils.data_prep.inputs.errors import InputError, Problem
from lsff_utils.data_prep.inputs.model import DataNeed, parse_files
from lsff_utils.data_prep.inputs.reader import read_files
from lsff_utils.data_prep.inputs.resolve import ResolvedNeed, resolve_needs
from lsff_utils.data_prep.inputs.spec import (
    GLOBAL_FILE,
    SPEC,
    Arm,
    arm_file,
    file_for_level,
    location_file,
    names_for_arm,
)
from lsff_utils.data_prep.strategies import ComputeStrategies

ArmInputs = dict[tuple[str, str], dict[str, ResolvedNeed]]


def load_inputs(inputs_dir: pathlib.Path) -> ArmInputs:
    """Each configured arm's resolved data needs. Raise one InputError with all problems."""
    arms = configured_arms()
    strategies = ComputeStrategies()
    running_arms = [arm for arm in arms if arm.runs]

    inputs_files, problems = read_files(inputs_dir, arms)
    parsed, parse_problems = parse_files(inputs_files, running_arms, strategies.strategies)
    resolved, resolve_problems = resolve_needs(
        parsed, strategies.strategies, inputs_dir, running_arms
    )
    arm_inputs_by_arm, missing_problems = _build_arm_inputs(running_arms, parsed, resolved)

    problems += parse_problems + resolve_problems + missing_problems
    if problems:
        raise InputError(problems)
    return arm_inputs_by_arm


def _build_arm_inputs(
    arms: Sequence[Arm],
    parsed: dict[str, dict[str, DataNeed]],
    resolved: dict[str, dict[str, ResolvedNeed]],
) -> tuple[ArmInputs, list[Problem]]:
    """Each arm's data needs from its three files, and a problem per missing required one."""
    arm_inputs_by_arm: ArmInputs = {}
    missing: dict[tuple[str, str], list[Arm]] = {}
    for arm in arms:
        arm_inputs: dict[str, ResolvedNeed] = {}
        for display_path in (
            arm_file(arm.location, arm.vehicle),
            location_file(arm.location),
            GLOBAL_FILE,
        ):
            arm_inputs.update(resolved.get(display_path, {}))
        arm_inputs_by_arm[(arm.location, arm.vehicle)] = arm_inputs

        for need_spec in SPEC:
            display_path = file_for_level(need_spec.level, arm)
            if not need_spec.required(arm) or display_path not in parsed:
                continue
            for name in names_for_arm(need_spec, arm):
                if name not in parsed[display_path]:
                    missing.setdefault((display_path, name), []).append(arm)

    problems = [
        Problem(
            display_path,
            1,
            f"missing data need '{name}', required for "
            + ", ".join(f"{arm.location} {arm.vehicle}" for arm in requiring),
        )
        for (display_path, name), requiring in missing.items()
    ]
    return arm_inputs_by_arm, problems


def configured_arms() -> list[Arm]:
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
