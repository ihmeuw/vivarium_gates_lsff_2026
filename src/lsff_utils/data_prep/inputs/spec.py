"""The data needs spec: every data need the YAML inputs may hold, and which arms need it."""

import dataclasses
import itertools
from typing import Callable, Sequence

DIMENSIONS = frozenset({"wealth_quintile", "sex", "scenario", "age_group"})
LEVELS = ("arm", "location", "global")
GLOBAL_FILE = "global.yaml"
LOCATION_FILE = "location.yaml"
DATA_DIR = "data"
ACTIVE_STAGES = ("data_prep", "results")


@dataclasses.dataclass(frozen=True)
class Arm:
    """One location and vehicle pair from the arm list."""

    location: str
    """The location, such as `nigeria`."""
    vehicle: str
    """The vehicle, such as `wheat`."""
    fortificants: tuple[str, ...]
    """The fortificants added to the vehicle in this arm."""
    scenarios: tuple[str, ...]
    """The intervention scenarios of this arm."""
    run_through: str = "data_prep"
    """The last pipeline stage this arm runs through, or `none` to skip it."""

    def is_active(self) -> bool:
        """Whether the arm is active (`run_through` is not `none`), so inputs are checked."""
        return self.run_through in ACTIVE_STAGES


@dataclasses.dataclass(frozen=True)
class DataNeedSpec:
    """The rules for one kind of data need, before any arm fills in its name.

    For example, `{fortificant}_baseline_coverage` is held in each arm file, has one
    `value` in `proportion` by `wealth_quintile`, and every arm requires it. For an arm
    with folate and iron, it matches two keys: `folate_baseline_coverage` and
    `iron_baseline_coverage`.
    """

    name: str
    """The name, such as `consumption` or `{fortificant}_baseline_coverage`."""
    level: str
    """Which file holds it: `arm` (`nigeria/wheat.yaml`), `location` or `global`."""
    values: dict[str, str]
    """The unit of each value by value name, such as `{"mean": "g/day", "sd": "g/day"}`."""
    dimensions: frozenset[str]
    """The dimensions the values may vary by, such as `{"wealth_quintile"}`."""
    required: Callable[[Arm], bool]
    """Whether an arm requires this data need, such as only arms that fortify with iron."""


def _is_any_arm(arm: Arm) -> bool:
    """Every arm requires the data need."""
    return True


def _is_nigeria_arm(arm: Arm) -> bool:
    """Only Nigeria arms require the data need."""
    return arm.location == "nigeria"


def _is_iron_arm(arm: Arm) -> bool:
    """Only arms that fortify with iron require the data need."""
    return "iron" in arm.fortificants


_QUINTILE = frozenset({"wealth_quintile"})
_SCENARIO_QUINTILE = frozenset({"scenario", "wealth_quintile"})

SPEC: list[DataNeedSpec] = [
    DataNeedSpec(
        "consumption",
        "arm",
        {"share": "proportion", "mean": "g/day", "sd": "g/day"},
        _QUINTILE,
        _is_any_arm,
    ),
    DataNeedSpec(
        "u5_consumption",
        "arm",
        {"mean": "g/day", "sd": "g/day"},
        frozenset({"sex"}),
        _is_nigeria_arm,
    ),
    DataNeedSpec("fortifiability", "arm", {"value": "proportion"}, _QUINTILE, _is_any_arm),
    DataNeedSpec(
        "{fortificant}_baseline_coverage",
        "arm",
        {"value": "proportion"},
        _QUINTILE,
        _is_any_arm,
    ),
    DataNeedSpec(
        "{fortificant}_baseline_effectiveness",
        "arm",
        {"value": "proportion"},
        _QUINTILE,
        _is_any_arm,
    ),
    DataNeedSpec(
        "{fortificant}_baseline_concentration",
        "arm",
        {"value": "mcg/g"},
        _QUINTILE,
        _is_any_arm,
    ),
    DataNeedSpec(
        "{fortificant}_intervention_coverage",
        "arm",
        {"value": "proportion"},
        _SCENARIO_QUINTILE,
        _is_any_arm,
    ),
    DataNeedSpec(
        "{fortificant}_intervention_effectiveness",
        "arm",
        {"value": "proportion"},
        _SCENARIO_QUINTILE,
        _is_any_arm,
    ),
    DataNeedSpec(
        "{fortificant}_intervention_concentration",
        "arm",
        {"value": "mcg/g"},
        frozenset({"scenario"}),
        _is_any_arm,
    ),
    DataNeedSpec(
        "{vehicle}_hb_effect", "global", {"value": "g/L"}, frozenset(), _is_iron_arm
    ),
    DataNeedSpec(
        "bw_effect", "global", {"value": "g/(mg/person-day)"}, frozenset(), _is_iron_arm
    ),
]


def get_arm_file(location: str, vehicle: str) -> str:
    """The path of an arm's inputs file, relative to the inputs directory."""
    return f"{location}/{vehicle}.yaml"


def get_location_file(location: str) -> str:
    """The path of a location's inputs file, relative to the inputs directory."""
    return f"{location}/{LOCATION_FILE}"


def get_file_for_level(level: str, arm: Arm) -> str:
    """The inputs file that holds an arm's data needs of the given level."""
    if level == "arm":
        return get_arm_file(arm.location, arm.vehicle)
    if level == "location":
        return get_location_file(arm.location)
    return GLOBAL_FILE


def get_names_for_arm(need_spec: DataNeedSpec, arm: Arm) -> list[str]:
    """The concrete data need names a spec entry gives for one arm."""
    fortificants = arm.fortificants if "{fortificant}" in need_spec.name else ("",)
    vehicles = (arm.vehicle,) if "{vehicle}" in need_spec.name else ("",)
    return [
        need_spec.name.replace("{fortificant}", fortificant).replace("{vehicle}", vehicle)
        for fortificant, vehicle in itertools.product(fortificants, vehicles)
    ]


def expand_spec(
    spec: Sequence[DataNeedSpec], arms: Sequence[Arm]
) -> dict[str, dict[str, DataNeedSpec]]:
    """The data need names each inputs file may hold, and the spec entry of each name."""
    expanded: dict[str, dict[str, DataNeedSpec]] = {GLOBAL_FILE: {}}
    for arm in arms:
        expanded.setdefault(get_location_file(arm.location), {})
        expanded.setdefault(get_arm_file(arm.location, arm.vehicle), {})
    for arm in arms:
        for need_spec in spec:
            file_needs = expanded[get_file_for_level(need_spec.level, arm)]
            for name in get_names_for_arm(need_spec, arm):
                file_needs[name] = need_spec
    return expanded
