"""Where the YAML inputs files, the extracts and the data need outputs are.

There is one inputs file per arm, one per location, and one global file. There is one
microdata extract per survey and location, with a record of its settings, and one Gates
Foundation snapshot. There is one output per data need of each inputs file.
"""

from __future__ import annotations

from enum import StrEnum

GLOBAL_FILE = "global.yaml"
LOCATION_FILE = "location.yaml"
DATA_DIR = "data"
GATES_FOUNDATION_EXTRACT_FILE = "gates_foundation.csv"
"""The path of the Gates Foundation snapshot, relative to the extracts directory. It holds
every location."""


class Scope(StrEnum):
    """Which arms share a data need: one arm, the arms of one location, or all arms.

    The scope decides which inputs file holds the data need: the arm file, the location
    file or the global file.
    """

    ARM = "arm"
    LOCATION = "location"
    GLOBAL = "global"

    @classmethod
    def from_path(cls, display_path: str) -> Scope:
        """Return the scope of an inputs file from its path."""
        if display_path == GLOBAL_FILE:
            return cls.GLOBAL
        if display_path.endswith(f"/{LOCATION_FILE}"):
            return cls.LOCATION
        return cls.ARM

    def describe_file(self) -> str:
        """Return the path pattern of this scope's file, like `<location>/<vehicle>.yaml`."""
        return FILE_TEMPLATES[self].format(location="<location>", vehicle="<vehicle>")


FILE_TEMPLATES = {
    Scope.ARM: "{location}/{vehicle}.yaml",
    Scope.LOCATION: "{location}/" + LOCATION_FILE,
    Scope.GLOBAL: GLOBAL_FILE,
}


def get_inputs_file(location: str | None = None, vehicle: str | None = None) -> str:
    """Return the path of an inputs file, relative to the inputs directory.

    Parameters
    ----------
    location
        The location, in any case, such as `Nigeria`. None for the global file.
    vehicle
        The vehicle, such as `wheat`. None for the file of a location or the global file.

    Raises
    ------
    ValueError
        If a vehicle is given without a location.
    """
    if location is None:
        if vehicle is not None:
            raise ValueError(f"vehicle '{vehicle}' is given without a location")
        return FILE_TEMPLATES[Scope.GLOBAL]
    scope = Scope.LOCATION if vehicle is None else Scope.ARM
    return FILE_TEMPLATES[scope].format(location=location.lower(), vehicle=vehicle)


def get_output_file(name: str, inputs_file: str) -> str:
    """Return the path of a data need's CSV, relative to the outputs directory.

    The path is the name of the data need, and then the place of its inputs file:

    - `global.yaml` gives `bw_effect.csv`.
    - `nigeria/location.yaml` gives `birth_weight_disparities/nigeria.csv`.
    - `nigeria/wheat.yaml` gives `fortifiability/nigeria/wheat.csv`.

    So a value that does not vary by location or vehicle is written once. A data need in a
    group has a directory for its group, such as `consumption/share/nigeria/wheat.csv`.

    Parameters
    ----------
    name
        The full name of the data need, such as `fortifiability` or `consumption.share`.
    inputs_file
        The inputs file that gives the value, relative to the inputs directory, such as
        `nigeria/wheat.yaml`, `nigeria/location.yaml` or `global.yaml`.
    """
    name_path = name.replace(".", "/")
    scope = Scope.from_path(inputs_file)
    if scope == Scope.GLOBAL:
        return f"{name_path}.csv"
    if scope == Scope.LOCATION:
        location = inputs_file.removesuffix(f"/{LOCATION_FILE}")
        return f"{name_path}/{location}.csv"
    return f"{name_path}/{inputs_file.removesuffix('.yaml')}.csv"


def get_microdata_extract_file(survey: str, location: str) -> str:
    """Return the path of a microdata extract, relative to the extracts directory.

    The survey `dhs` and the location `nigeria` give `nigeria/dhs.csv`.
    """
    return f"{location}/{survey}.csv"


def get_microdata_record_file(survey: str, location: str) -> str:
    """Return the path of the settings record of a microdata extract, relative to the
    extracts directory.

    The survey `dhs` and the location `nigeria` give `nigeria/dhs_sources.json`.
    """
    return f"{location}/{survey}_sources.json"
