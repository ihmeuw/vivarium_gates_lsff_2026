"""Where the YAML inputs files are: one per arm, one per location, and one global file."""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lsff_utils.data_prep.inputs.arms import Arm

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


_FILE_TEMPLATES = {
    Scope.ARM: "{location}/{vehicle}.yaml",
    Scope.LOCATION: "{location}/" + LOCATION_FILE,
    Scope.GLOBAL: GLOBAL_FILE,
}


def get_file(scope: Scope, arm: Arm) -> str:
    """Return the path of an arm's file for a scope, relative to the inputs directory."""
    return _FILE_TEMPLATES[scope].format(location=arm.location, vehicle=arm.vehicle)


def describe_file(scope: Scope) -> str:
    """Return the path pattern of a scope's file, such as `<location>/<vehicle>.yaml`."""
    return _FILE_TEMPLATES[scope].format(location="<location>", vehicle="<vehicle>")


def get_scope(display_path: str) -> Scope:
    """Return the scope of an inputs file from its path."""
    if display_path == GLOBAL_FILE:
        return Scope.GLOBAL
    if display_path.endswith(f"/{LOCATION_FILE}"):
        return Scope.LOCATION
    return Scope.ARM
