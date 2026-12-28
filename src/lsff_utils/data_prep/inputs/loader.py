"""Load the YAML inputs: the data needs of one file, and the microdata settings of all."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from lsff_utils.data_prep import arms
from lsff_utils.data_prep.inputs import fields, parser, reader, resolve, validation
from lsff_utils.data_prep.inputs.errors import ProblemCollector

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Any

    from lsff_utils.data_prep.inputs.input_data_need import InputDataNeed


def load_inputs(
    inputs_dir: Path, inputs_file: str, extracts_dir: Path
) -> dict[str, InputDataNeed]:
    """Return the resolved data needs of one inputs file, by name.

    Loading runs in three stages: read the file, parse it, then resolve its data needs.
    Each stage checks everything it covers, and raises one InputError with all of its
    problems before the next stage starts. No other inputs file is read.

    Parameters
    ----------
    inputs_dir
        The directory of the YAML inputs.
    inputs_file
        The inputs file of an active arm, relative to `inputs_dir`, such as
        `nigeria/wheat.yaml`, `nigeria/location.yaml` or `global.yaml`.
    extracts_dir
        The directory of the extracts that lookup sources such as `gates_foundation` read.

    Returns
    -------
        Each data need of the file, by name. Empty for a file with no data needs, and for a
        `location.yaml` or `global.yaml` that does not exist.

    Raises
    ------
    InputError
        If a stage finds a problem in the file.
    """
    active_arms = [arm for arm in arms.get_configured_arms() if arm.is_active()]
    contents = reader.read_file(inputs_dir, inputs_file)
    needs = parser.parse_file(inputs_file, contents, active_arms)
    resolve.resolve_data_needs(needs.values(), inputs_dir, extracts_dir)
    return needs


def load_microdata_settings(inputs_dir: Path) -> dict[str, dict[str, Mapping[str, Any]]]:
    """Return the microdata settings of every location, by survey and then by location.

    They come from the `microdata` section of the `location.yaml` of each location in the
    arm list, active or not. Only that section is checked, so a problem in a data need does
    not raise an error here.

    Parameters
    ----------
    inputs_dir
        The directory of the YAML inputs.

    Returns
    -------
        The settings, as `{survey: {location: settings}}`, such as
        `{"dhs": {"nigeria": {"round": "2023-2024", ...}}}`. A location with no
        `location.yaml` or no `microdata` section is left out, and so is a survey that no
        location has.

    Raises
    ------
    InputError
        If a `location.yaml` is not valid YAML or not a mapping, or if a `microdata` section
        has a problem. The problems of the sections of all locations are raised together.
    """
    # The arms of a location share its file, so each file is read once
    # TODO: MIC-7957, decide whether to skip inactive locations. Today a survey has one
    # extract for all locations, so leaving one out would trigger a new extraction.
    location_by_file = {arm.location_file: arm.location for arm in arms.get_configured_arms()}
    settings_by_survey: dict[str, dict[str, Mapping[str, Any]]] = {}
    with ProblemCollector() as problems:
        for location_file, location in location_by_file.items():
            contents = reader.read_file(inputs_dir, location_file)
            if contents is None:
                continue
            if not isinstance(contents, Mapping):
                message = f"{location_file} must be a mapping of data needs"
                problems.add(location_file, 1, message)
                continue
            if fields.MICRODATA_KEY not in contents:
                continue
            section = contents[fields.MICRODATA_KEY]
            section_is_valid = validation.check_microdata(
                display_path=location_file,
                body=section,
                line=reader.get_key_line(contents, fields.MICRODATA_KEY, 1),
                problems=problems,
            )
            if not section_is_valid:
                continue
            for survey, settings in section.items():
                settings_by_survey.setdefault(survey, {})[location] = settings
    return settings_by_survey
