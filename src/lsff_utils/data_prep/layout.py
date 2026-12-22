"""Where the YAML inputs files are: one per arm, one per location, and one global file."""

from __future__ import annotations

from enum import StrEnum

GLOBAL_FILE = "global.yaml"
LOCATION_FILE = "location.yaml"
DATA_DIR = "data"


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
