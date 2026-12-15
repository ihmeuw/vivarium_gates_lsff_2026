"""The arms: each location and vehicle pair in the arm list, and its inputs files."""

import dataclasses

import pandas as pd

from lsff_utils.data_prep.inputs import layout
from lsff_utils.data_prep.inputs.layout import Scope

_ACTIVE_STAGES = ("data_prep", "results")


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
        return layout.get_file(Scope.ARM, self)

    @property
    def location_file(self) -> str:
        """The path of the arm's location file, such as `nigeria/location.yaml`."""
        return layout.get_file(Scope.LOCATION, self)

    def is_active(self) -> bool:
        """Whether the arm is active (`run_through` is not `none`), so inputs are checked."""
        return self.run_through in _ACTIVE_STAGES


def build_arms(arm_rows: pd.DataFrame) -> list[Arm]:
    """Return one Arm per location and vehicle in the arm list, including `none` arms.

    Parameters
    ----------
    arm_rows
        One row per location, fortificant, vehicle and intervention scenario, with columns
        `location`, `fortificant`, `vehicle`, `intervention_scenario` and `run_through`, as
        `config_utils.get_location_fortificant_vehicle_intervention_scenarios` returns.
        Fortificants of `all` must already be expanded.

    Returns
    -------
        One Arm per `(location, vehicle)` pair, in the order the pairs first appear.
    """
    return [
        Arm(
            location=location,
            vehicle=vehicle,
            # Dedupe and sort: each fortificant has a row per scenario, and can be listed
            # both by name and in "all"
            fortificants=tuple(sorted(set(rows.fortificant))),
            scenarios=tuple(pd.unique(rows.intervention_scenario)),
            run_through=rows.run_through.iloc[0],
        )
        for (location, vehicle), rows in arm_rows.groupby(["location", "vehicle"], sort=False)
    ]
