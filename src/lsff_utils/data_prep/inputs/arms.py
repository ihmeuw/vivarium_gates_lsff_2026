"""The arms: each location and vehicle pair in the arm list, and its inputs files."""

import dataclasses
from collections import defaultdict
from collections.abc import Mapping, Sequence

import pandas as pd

from lsff_utils.data_prep.inputs import layout
from lsff_utils.data_prep.inputs.layout import Level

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

    @property
    def file(self) -> str:
        """The path of the arm's inputs file, such as `nigeria/wheat.yaml`."""
        return layout.get_file(Level.ARM, self)

    @property
    def location_file(self) -> str:
        """The path of the arm's location file, such as `nigeria/location.yaml`."""
        return layout.get_file(Level.LOCATION, self)

    def is_active(self) -> bool:
        """Whether the arm is active (`run_through` is not `none`), so inputs are checked."""
        return self.run_through in ACTIVE_STAGES


def build_arms(
    location_fortificant_vehicles: pd.DataFrame,
    all_fortificants: Sequence[str],
    scenarios_by_arm: Mapping[tuple[str, str], Sequence[str]],
) -> list[Arm]:
    """Return one Arm per location and vehicle in the arm list, including `none` arms.

    Parameters
    ----------
    location_fortificant_vehicles
        The arm list, with columns `location`, `fortificant`, `vehicle` and `run_through`.
        A fortificant of `all` means every fortificant in `all_fortificants`.
    all_fortificants
        The fortificants that `all` stands for.
    scenarios_by_arm
        The intervention scenarios of each arm, by `(location, vehicle)`.

    Returns
    -------
        One Arm per `(location, vehicle)` pair, in the order the pairs first appear.
    """
    fortificants_by_arm: defaultdict[tuple[str, str], list[str]] = defaultdict(list)
    run_through_by_arm: dict[tuple[str, str], str] = {}
    for row in location_fortificant_vehicles.itertuples(index=False):
        key = (row.location, row.vehicle)
        if row.fortificant == "all":
            fortificants_by_arm[key].extend(all_fortificants)
        else:
            fortificants_by_arm[key].append(row.fortificant)
        run_through_by_arm[key] = row.run_through
    return [
        Arm(
            location=location,
            vehicle=vehicle,
            # Dedupe and sort: a fortificant can be in two rows, by name and in "all"
            fortificants=tuple(sorted(set(fortificants))),
            scenarios=tuple(scenarios_by_arm[(location, vehicle)]),
            run_through=run_through_by_arm[(location, vehicle)],
        )
        for (location, vehicle), fortificants in fortificants_by_arm.items()
    ]
