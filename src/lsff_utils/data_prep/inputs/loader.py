"""Load, check and resolve every YAML inputs file for the configured arms."""

import pathlib
from typing import Sequence

from lsff_utils import config_utils
from lsff_utils.data_prep import compute_strategies
from lsff_utils.data_prep.inputs.errors import InputError, Problem
from lsff_utils.data_prep.inputs.model import DataNeed, parse_files
from lsff_utils.data_prep.inputs.reader import read_files
from lsff_utils.data_prep.inputs.resolve import ResolvedNeed, resolve_needs
from lsff_utils.data_prep.inputs.spec import (
    GLOBAL_FILE,
    SPEC,
    Arm,
    DataNeedSpec,
    arm_file,
    file_for_level,
    location_file,
    names_for_arm,
)
from lsff_utils.data_prep.strategies import ComputeStrategies

ArmConfigs = dict[tuple[str, str], dict[str, ResolvedNeed]]


def load_inputs(
    inputs_dir: pathlib.Path,
    arms: Sequence[Arm],
    *,
    spec: Sequence[DataNeedSpec] | None = None,
    strategies: ComputeStrategies | None = None,
) -> ArmConfigs:
    """Each running arm's resolved data needs. Raise one InputError with all problems."""
    inputs_dir = pathlib.Path(inputs_dir)
    spec = SPEC if spec is None else spec
    strategies = ComputeStrategies(compute_strategies) if strategies is None else strategies
    running_arms = [arm for arm in arms if arm.runs]

    config_files, problems = read_files(inputs_dir, arms)
    parsed, parse_problems = parse_files(
        config_files, spec, running_arms, strategies.strategies
    )
    resolved, resolve_problems = resolve_needs(
        parsed, strategies.strategies, inputs_dir, running_arms
    )
    arm_configs, config_problems = _build_arm_configs(running_arms, spec, parsed, resolved)

    problems += parse_problems + resolve_problems + config_problems
    if problems:
        raise InputError(problems)
    return arm_configs


def _build_arm_configs(
    arms: Sequence[Arm],
    spec: Sequence[DataNeedSpec],
    parsed: dict[str, dict[str, DataNeed]],
    resolved: dict[str, dict[str, ResolvedNeed]],
) -> tuple[ArmConfigs, list[Problem]]:
    """Each arm's data needs from its three files, and a problem per missing required one."""
    arm_configs: ArmConfigs = {}
    missing: dict[tuple[str, str], list[Arm]] = {}
    for arm in arms:
        arm_config: dict[str, ResolvedNeed] = {}
        for display_path in (
            arm_file(arm.location, arm.vehicle),
            location_file(arm.location),
            GLOBAL_FILE,
        ):
            arm_config.update(resolved.get(display_path, {}))
        arm_configs[(arm.location, arm.vehicle)] = arm_config

        for need_spec in spec:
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
    return arm_configs, problems


def configured_arms() -> list[Arm]:
    """One Arm per location and vehicle in the arm list, including `none` arms."""
    config = config_utils.get_config()
    listed = config_utils.get_location_fortificant_vehicles()
    fortificants_by_arm: dict[tuple[str, str], list[str]] = {}
    run_through_by_arm: dict[tuple[str, str], str] = {}
    for row in listed.itertuples(index=False):
        key = (row.location, row.vehicle)
        fortificants = (
            list(config["all_fortificants"])
            if row.fortificant == "all"
            else [row.fortificant]
        )
        arm_fortificants = fortificants_by_arm.setdefault(key, [])
        arm_fortificants.extend(
            fortificant for fortificant in fortificants if fortificant not in arm_fortificants
        )
        run_through_by_arm[key] = row.run_through
    return [
        Arm(
            location=location,
            vehicle=vehicle,
            fortificants=tuple(fortificants),
            scenarios=tuple(
                config_utils.get_intervention_scenarios(location, vehicle, config)
            ),
            run_through=run_through_by_arm[(location, vehicle)],
        )
        for (location, vehicle), fortificants in fortificants_by_arm.items()
    ]
