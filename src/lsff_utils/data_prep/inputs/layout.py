"""Where the YAML inputs files are: one per arm, one per location, and one global file."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lsff_utils.data_prep.inputs.arms import Arm

GLOBAL_FILE = "global.yaml"
LOCATION_FILE = "location.yaml"
DATA_DIR = "data"
_FILE_TEMPLATES = {
    "arm": "{location}/{vehicle}.yaml",
    "location": "{location}/" + LOCATION_FILE,
    "global": GLOBAL_FILE,
}
LEVELS = tuple(_FILE_TEMPLATES)


def get_file(level: str, arm: Arm) -> str:
    """Return the path of an arm's file for a level, relative to the inputs directory."""
    return _FILE_TEMPLATES[level].format(location=arm.location, vehicle=arm.vehicle)


def describe_file(level: str) -> str:
    """Return the path pattern of a level's file, such as `<location>/<vehicle>.yaml`."""
    return _FILE_TEMPLATES[level].format(location="<location>", vehicle="<vehicle>")


def get_level(display_path: str) -> str:
    """Return the level of an inputs file from its path: `arm`, `location` or `global`."""
    if display_path == GLOBAL_FILE:
        return "global"
    if display_path.endswith(f"/{LOCATION_FILE}"):
        return "location"
    return "arm"
