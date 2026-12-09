"""The data needs spec: every data need the YAML inputs may hold, and which arms need it."""

import dataclasses
import itertools
from collections import defaultdict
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


def _is_any_arm(arm: Arm) -> bool:
    """Every arm requires the data need."""
    return True


@dataclasses.dataclass(frozen=True, kw_only=True)
class DataNeedKind:
    """A kind of data need, before any arm fills in its name.

    Each data need in an inputs file is an example of one kind, and follows its rules.

    For example, `{fortificant}_baseline_coverage` is held in each arm file, has one
    `value` in `proportion` that does not vary by scenario, and every arm requires it. For
    an arm with folate and iron, it matches two keys: `folate_baseline_coverage` and
    `iron_baseline_coverage`.
    """

    name: str
    """The name, such as `consumption` or `{fortificant}_baseline_coverage`."""
    level: str = "arm"
    """Which file holds it: `arm` (`nigeria/wheat.yaml`), `location` or `global`."""
    units: dict[str, str]
    """The unit of each value by value name, such as `{"mean": "g/day", "sd": "g/day"}`."""
    varies_by_scenario: bool = False
    """Whether the values may vary by `scenario`. They may vary by any other dimension."""
    required: Callable[[Arm], bool] = _is_any_arm
    """Whether an arm requires this data need, such as only arms that fortify with iron."""

    @property
    def value_names(self) -> list[str]:
        """The names of the data need's values, such as `["mean", "sd"]`."""
        return list(self.units)


def _is_nigeria_arm(arm: Arm) -> bool:
    """Only Nigeria arms require the data need."""
    return arm.location == "nigeria"


def _is_iron_arm(arm: Arm) -> bool:
    """Only arms that fortify with iron require the data need."""
    return "iron" in arm.fortificants


DATA_NEED_KINDS: list[DataNeedKind] = [
    DataNeedKind(
        name="consumption",
        units={"share": "proportion", "mean": "g/day", "sd": "g/day"},
    ),
    DataNeedKind(
        name="u5_consumption",
        units={"mean": "g/day", "sd": "g/day"},
        required=_is_nigeria_arm,
    ),
    DataNeedKind(name="fortifiability", units={"value": "proportion"}),
    DataNeedKind(name="{fortificant}_baseline_coverage", units={"value": "proportion"}),
    DataNeedKind(name="{fortificant}_baseline_effectiveness", units={"value": "proportion"}),
    DataNeedKind(name="{fortificant}_baseline_concentration", units={"value": "mcg/g"}),
    DataNeedKind(
        name="{fortificant}_intervention_coverage",
        units={"value": "proportion"},
        varies_by_scenario=True,
    ),
    DataNeedKind(
        name="{fortificant}_intervention_effectiveness",
        units={"value": "proportion"},
        varies_by_scenario=True,
    ),
    DataNeedKind(
        name="{fortificant}_intervention_concentration",
        units={"value": "mcg/g"},
        varies_by_scenario=True,
    ),
    DataNeedKind(
        name="{vehicle}_hb_effect",
        level="global",
        units={"value": "g/L"},
        required=_is_iron_arm,
    ),
    DataNeedKind(
        name="bw_effect",
        level="global",
        units={"value": "g/(mg/person-day)"},
        required=_is_iron_arm,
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


def get_names_for_arm(need_kind: DataNeedKind, arm: Arm) -> list[str]:
    """The concrete data need names a kind gives for one arm."""
    fortificants = arm.fortificants if "{fortificant}" in need_kind.name else ("",)
    vehicles = (arm.vehicle,) if "{vehicle}" in need_kind.name else ("",)
    return [
        need_kind.name.replace("{fortificant}", fortificant).replace("{vehicle}", vehicle)
        for fortificant, vehicle in itertools.product(fortificants, vehicles)
    ]


def expand_kinds(
    kinds: Sequence[DataNeedKind], arms: Sequence[Arm]
) -> defaultdict[str, dict[str, DataNeedKind]]:
    """Return the data need names each inputs file may hold, and the kind of each name.

    A kind's name can contain `{fortificant}` and `{vehicle}`. For each arm, these are
    replaced with the arm's fortificants and vehicle. For a wheat arm with iron and folate:

    - `fortifiability` stays `fortifiability`.
    - `{fortificant}_baseline_coverage` becomes `iron_baseline_coverage` and
      `folate_baseline_coverage`.
    - `{vehicle}_hb_effect` becomes `wheat_hb_effect`.

    Each name goes in the file for its kind's level. Arms share `global.yaml` and their
    location file, so those files get the names of every arm.

    `DataNeedKind.required` is not used here: a file may hold a data need that no arm
    requires. `model._check_required_needs` checks the required ones.

    Parameters
    ----------
    kinds
        The data need kinds, such as `DATA_NEED_KINDS`.
    arms
        The arms whose data need names to fill in.

    Returns
    -------
        The data need kinds of each file, as `{path: {data need name: DataNeedKind}}`. The
        path is relative to the inputs directory, such as `nigeria/wheat.yaml`. A file that
        may hold no data needs is not a key, and looking it up gives an empty dict.
    """
    expanded: defaultdict[str, dict[str, DataNeedKind]] = defaultdict(dict)
    for arm in arms:
        for need_kind in kinds:
            file_needs = expanded[get_file_for_level(need_kind.level, arm)]
            for name in get_names_for_arm(need_kind, arm):
                file_needs[name] = need_kind
    return expanded
