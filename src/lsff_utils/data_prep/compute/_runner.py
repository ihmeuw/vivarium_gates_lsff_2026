"""Compute and write the data needs of one inputs file."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from loguru import logger

from lsff_utils.data_prep import arms, layout
from lsff_utils.data_prep.compute import coverage
from lsff_utils.data_prep.layout import Scope

if TYPE_CHECKING:
    from collections.abc import Iterable

    from lsff_utils.data_prep.data_need import DataNeed


def compute_data_needs(
    inputs_dir: Path,
    inputs_file: str,
    extracts_dir: Path,
    outputs_dir: Path,
    output_files: Iterable[str | Path],
) -> None:
    """Compute the data needs of one inputs file, and write the given output files.

    An arm file also gives the data needs that `coverage.calculate_coverage_needs` calculates. No other
    inputs file is read. Nothing is written if a data need cannot be computed.

    A data need whose path is not in `output_files` is computed but not written, and a log
    message names its path. A shared file can have one, such as the hemoglobin effect of a
    vehicle that only inactive arms use.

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
    output_files
        The files to write, one for each data need. Each path includes `outputs_dir`.
        Missing directories are made.
        `outputs.get_required_output_files` lists them, relative to `outputs_dir`.

    Raises
    ------
    InputError
        If loading finds a problem in the inputs file.
    ValueError
        If the coverage of an arm cannot be calculated, or if no data need of the inputs
        file gives one of the output files. The message names the inputs file.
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
    table_by_path = {
        outputs_dir / layout.get_output_file(need.name, need.path): need.table
        for need in [*needs.values(), *coverage_needs]
    }
    paths_to_write = [Path(output_file) for output_file in output_files]
    not_computed = [str(path) for path in paths_to_write if path not in table_by_path]
    if not_computed:
        raise ValueError(
            f"{inputs_file}: no data need gives these output files: {', '.join(not_computed)}"
        )
    not_written = [str(path) for path in table_by_path if path not in paths_to_write]
    if not_written:
        logger.info(
            f"{inputs_file}: not written, because no active arm requires them: "
            f"{', '.join(not_written)}"
        )
    # Write only when every data need is computed
    for path in paths_to_write:
        path.parent.mkdir(parents=True, exist_ok=True)
        table_by_path[path].to_csv(path, index=False)
