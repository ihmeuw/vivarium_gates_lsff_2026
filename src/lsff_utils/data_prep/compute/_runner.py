"""Compute and write the data needs of one inputs file."""

from __future__ import annotations

from typing import TYPE_CHECKING

from lsff_utils.data_prep import arms
from lsff_utils.data_prep.compute import coverage
from lsff_utils.data_prep.layout import Scope

if TYPE_CHECKING:
    from pathlib import Path

    from lsff_utils.data_prep.data_need import DataNeed


def compute_data_needs(
    inputs_dir: Path, inputs_file: str, extracts_dir: Path, outputs_dir: Path
) -> None:
    """Compute every data need of one inputs file, and write each one to its own CSV.

    An arm file also gives the data needs that `coverage.calculate_coverage_needs` calculates. No other
    inputs file is read. Nothing is written if a data need cannot be computed.

    Parameters
    ----------
    inputs_dir
        The directory of the YAML inputs.
    inputs_file
        The inputs file of an active arm, relative to `inputs_dir`, such as
        `nigeria/wheat.yaml`.
    extracts_dir
        The directory of the extracts that lookup sources read.
    outputs_dir
        The directory of the outputs. `layout.get_output_file` gives the paths in it.

    Raises
    ------
    InputError
        If loading finds a problem in the inputs file.
    ValueError
        If the coverage of an arm cannot be calculated. The message names the inputs file.
    ComputeStrategyError
        If a compute strategy fails, or gives anything but one value named `value`.
    """
    # inputs imports compute.strategies, so an import at the top would be circular
    from lsff_utils.data_prep.inputs import loader

    needs = loader.load_inputs(inputs_dir, inputs_file, extracts_dir)
    for need in needs.values():
        need.compute()
    coverage_needs: list[DataNeed] = []
    if Scope.from_path(inputs_file) == Scope.ARM:
        arm = next(arm for arm in arms.get_configured_arms() if arm.file == inputs_file)
        coverage_needs = coverage.calculate_coverage_needs(needs, arm)
    # Write only when every data need is computed
    for data_need in [*needs.values(), *coverage_needs]:
        data_need.to_csv(outputs_dir)
