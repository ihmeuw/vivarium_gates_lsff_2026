"""Where the YAML inputs files are: one per arm, one per location, and one global file."""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lsff_utils.data_prep.inputs.arms import Arm

GLOBAL_FILE = "global.yaml"
LOCATION_FILE = "location.yaml"
DATA_DIR = "data"


class Level(StrEnum):
    """Which inputs file holds a data need: the arm file, location file or global file."""

    ARM = "arm"
    LOCATION = "location"
    GLOBAL = "global"


_FILE_TEMPLATES = {
    Level.ARM: "{location}/{vehicle}.yaml",
    Level.LOCATION: "{location}/" + LOCATION_FILE,
    Level.GLOBAL: GLOBAL_FILE,
}


def get_file(level: Level, arm: Arm) -> str:
    """Return the path of an arm's file for a level, relative to the inputs directory."""
    return _FILE_TEMPLATES[level].format(location=arm.location, vehicle=arm.vehicle)


def describe_file(level: Level) -> str:
    """Return the path pattern of a level's file, such as `<location>/<vehicle>.yaml`."""
    return _FILE_TEMPLATES[level].format(location="<location>", vehicle="<vehicle>")


def get_level(display_path: str) -> Level:
    """Return the level of an inputs file from its path."""
    if display_path == GLOBAL_FILE:
        return Level.GLOBAL
    if display_path.endswith(f"/{LOCATION_FILE}"):
        return Level.LOCATION
    return Level.ARM
