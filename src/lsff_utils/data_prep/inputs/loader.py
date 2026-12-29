"""Load the YAML inputs: the data needs of one file, and the microdata settings of the
active locations."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from lsff_utils.data_prep import arms
from lsff_utils.data_prep.inputs import fields, parser, reader, resolve, validation
from lsff_utils.data_prep.inputs.errors import InputError, ProblemCollector
from lsff_utils.data_prep.layout import Scope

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


def load_all_inputs(
    inputs_dir: Path, extracts_dir: Path
) -> dict[str, dict[str, InputDataNeed]]:
    """Return the resolved data needs of every inputs file of the active arms.

    The microdata settings are checked too, but not returned. A problem in one file does not
    stop the check of the others.

    Parameters
    ----------
    inputs_dir
        The directory of the YAML inputs.
    extracts_dir
        The directory of the extracts that lookup sources read.

    Returns
    -------
        What `load_inputs` returns for each file, as `{inputs file: {name: data need}}`.

    Raises
    ------
    InputError
        If any file has a problem. It has the problems of every file, from the first stage
        of `load_inputs` that fails in each.
    """
    # Arms can share a file, and each file is loaded once
    inputs_files = dict.fromkeys(
        arm.get_file(scope)
        for arm in arms.get_configured_arms()
        if arm.is_active()
        for scope in Scope
    )
    needs_by_file = {}
    with ProblemCollector() as problems:
        for inputs_file in inputs_files:
            try:
                needs_by_file[inputs_file] = load_inputs(
                    inputs_dir, inputs_file, extracts_dir
                )
            except InputError as error:
                problems.problems += error.problems
        try:
            load_microdata_settings(inputs_dir)
        except InputError as error:
            # Both loaders read the location files, so both can report the same problem
            problems.problems += [p for p in error.problems if p not in problems.problems]
    return needs_by_file


def load_microdata_settings(inputs_dir: Path) -> dict[str, Mapping[str, Mapping[str, Any]]]:
    """Return the microdata settings of every active location, by location and then by survey.

    They come from the `microdata` section of the `location.yaml` of each location that has
    an active arm. The file of any other location is not read, because no data need uses its
    extracts. Only the `microdata` section is checked, so a problem in a data need does not
    raise an error here.

    Parameters
    ----------
    inputs_dir
        The directory of the YAML inputs.

    Returns
    -------
        The settings, as `{location: {survey: settings}}`, such as
        `{"nigeria": {"dhs": {"round": "2023-2024", ...}}}`. A location with no
        `location.yaml` or no `microdata` section is left out.

    Raises
    ------
    InputError
        If a `location.yaml` is not valid YAML or not a mapping, or if a `microdata` section
        has a problem. The problems of the sections of all locations are raised together.
    """
    # Arms can share a location file, and each file is read once
    location_files = {
        arm.location: arm.location_file
        for arm in arms.get_configured_arms()
        if arm.is_active()
    }
    settings_by_location = {}
    with ProblemCollector() as problems:
        for location, location_file in location_files.items():
            contents = reader.read_file(inputs_dir, location_file)
            if contents is None:
                continue
            if not isinstance(contents, Mapping):
                message = f"{location_file} must be a mapping of data needs"
                problems.add(location_file, 1, message)
                continue
            if fields.MICRODATA_KEY not in contents:
                continue
            settings_by_survey = contents[fields.MICRODATA_KEY]
            section_is_valid = validation.check_microdata(
                display_path=location_file,
                body=settings_by_survey,
                line=reader.get_key_line(contents, fields.MICRODATA_KEY, 1),
                problems=problems,
            )
            if section_is_valid:
                settings_by_location[location] = settings_by_survey
    return settings_by_location
