"""The data needs spec: every data need the YAML inputs may hold, and which arms need it."""

import dataclasses
import itertools
from typing import Callable, Sequence

DIMENSIONS = frozenset({"wealth_quintile", "sex", "scenario", "age_group"})
LEVELS = ("arm", "location", "global")
GLOBAL_FILE = "global.yaml"
LOCATION_FILE = "location.yaml"
DATA_DIR = "data"
RUNNING_STAGES = ("data_prep", "results")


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

    @property
    def runs(self) -> bool:
        """Whether the arm runs, so that its inputs are checked."""
        return self.run_through in RUNNING_STAGES


@dataclasses.dataclass(frozen=True)
class DataNeedSpec:
    """One data need the inputs may hold, and the rules for it."""

    name: str
    """The name, which may contain `{fortificant}` or `{vehicle}`."""
    level: str
    """Which file holds it: `arm`, `location` or `global`."""
    values: dict[str, str]
    """The unit each value of the data need is expected in, by value name."""
    dimensions: frozenset[str]
    """The dimensions the values may vary by."""
    required: Callable[[Arm], bool]
    """Whether an arm requires this data need."""


@dataclasses.dataclass(frozen=True)
class ExpectedNeed:
    """A data need with its name filled in, as one inputs file may hold it."""

    name: str
    """The name with `{fortificant}` and `{vehicle}` filled in."""
    spec: DataNeedSpec
    """The spec entry the name came from."""
    required: bool
    """Whether any arm that reads this file requires the data need."""


def _every_arm(arm: Arm) -> bool:
    """Every arm requires the data need."""
    return True


def _nigeria_arm(arm: Arm) -> bool:
    """Only Nigeria arms require the data need."""
    return arm.location == "nigeria"


def _iron_arm(arm: Arm) -> bool:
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
        _every_arm,
    ),
    DataNeedSpec(
        "u5_consumption",
        "arm",
        {"mean": "g/day", "sd": "g/day"},
        frozenset({"sex"}),
        _nigeria_arm,
    ),
    DataNeedSpec("fortifiability", "arm", {"value": "proportion"}, _QUINTILE, _every_arm),
    DataNeedSpec(
        "{fortificant}_baseline_coverage",
        "arm",
        {"value": "proportion"},
        _QUINTILE,
        _every_arm,
    ),
    DataNeedSpec(
        "{fortificant}_baseline_effectiveness",
        "arm",
        {"value": "proportion"},
        _QUINTILE,
        _every_arm,
    ),
    DataNeedSpec(
        "{fortificant}_baseline_concentration",
        "arm",
        {"value": "mcg/g"},
        _QUINTILE,
        _every_arm,
    ),
    DataNeedSpec(
        "{fortificant}_intervention_coverage",
        "arm",
        {"value": "proportion"},
        _SCENARIO_QUINTILE,
        _every_arm,
    ),
    DataNeedSpec(
        "{fortificant}_intervention_effectiveness",
        "arm",
        {"value": "proportion"},
        _SCENARIO_QUINTILE,
        _every_arm,
    ),
    DataNeedSpec(
        "{fortificant}_intervention_concentration",
        "arm",
        {"value": "mcg/g"},
        frozenset({"scenario"}),
        _every_arm,
    ),
    DataNeedSpec("{vehicle}_hb_effect", "global", {"value": "g/L"}, frozenset(), _iron_arm),
    DataNeedSpec(
        "bw_effect", "global", {"value": "g/(mg/person-day)"}, frozenset(), _iron_arm
    ),
]


def arm_file(location: str, vehicle: str) -> str:
    """The path of an arm's inputs file, relative to the inputs directory."""
    return f"{location}/{vehicle}.yaml"


def location_file(location: str) -> str:
    """The path of a location's inputs file, relative to the inputs directory."""
    return f"{location}/{LOCATION_FILE}"


def file_for_level(level: str, arm: Arm) -> str:
    """The inputs file that holds an arm's data needs of the given level."""
    if level == "arm":
        return arm_file(arm.location, arm.vehicle)
    if level == "location":
        return location_file(arm.location)
    return GLOBAL_FILE


def names_for_arm(need_spec: DataNeedSpec, arm: Arm) -> list[str]:
    """The concrete data need names a spec entry gives for one arm."""
    fortificants = arm.fortificants if "{fortificant}" in need_spec.name else ("",)
    vehicles = (arm.vehicle,) if "{vehicle}" in need_spec.name else ("",)
    return [
        need_spec.name.replace("{fortificant}", fortificant).replace("{vehicle}", vehicle)
        for fortificant, vehicle in itertools.product(fortificants, vehicles)
    ]


def expand_spec(
    spec: Sequence[DataNeedSpec], arms: Sequence[Arm]
) -> dict[str, dict[str, ExpectedNeed]]:
    """The concrete data needs each inputs file may hold, keyed by file path then name."""
    expanded: dict[str, dict[str, ExpectedNeed]] = {GLOBAL_FILE: {}}
    for arm in arms:
        expanded.setdefault(location_file(arm.location), {})
        expanded.setdefault(arm_file(arm.location, arm.vehicle), {})
    for arm in arms:
        for need_spec in spec:
            file_needs = expanded[file_for_level(need_spec.level, arm)]
            required = bool(need_spec.required(arm))
            for name in names_for_arm(need_spec, arm):
                previous = file_needs.get(name)
                file_needs[name] = ExpectedNeed(
                    name, need_spec, required or (previous is not None and previous.required)
                )
    return expanded
