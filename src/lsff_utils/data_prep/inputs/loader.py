"""Load, check and resolve one YAML inputs file."""

from __future__ import annotations

from typing import TYPE_CHECKING

from lsff_utils.data_prep import arms, layout
from lsff_utils.data_prep.inputs import parser, reader, resolve

if TYPE_CHECKING:
    from pathlib import Path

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
        The inputs file, relative to `inputs_dir`, such as `nigeria/wheat.yaml`,
        `nigeria/location.yaml` or `global.yaml`.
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
    ValueError
        If `inputs_file` is not an inputs file of an active arm.
    """
    active_arms = [arm for arm in arms.get_configured_arms() if arm.is_active()]
    active_files = {layout.GLOBAL_FILE}
    for arm in active_arms:
        active_files |= {arm.file, arm.location_file}
    if inputs_file not in active_files:
        raise ValueError(
            f"'{inputs_file}' is not an inputs file of an active arm. The inputs files are: "
            f"{', '.join(sorted(active_files))}."
        )

    contents = reader.read_file(inputs_dir, inputs_file)
    needs = parser.parse_file(inputs_file, contents, active_arms)
    resolve.resolve_data_needs(needs.values(), inputs_dir, extracts_dir)
    return needs
