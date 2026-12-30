"""Which outputs data prep must give: one CSV per data need of each inputs file."""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from lsff_utils.data_prep import layout
from lsff_utils.data_prep.compute import coverage
from lsff_utils.data_prep.inputs import input_data_need

if TYPE_CHECKING:
    from collections.abc import Sequence

    from lsff_utils.data_prep.arms import Arm


def get_required_output_files(arms: Sequence[Arm]) -> dict[str, list[str]]:
    """Return the outputs that each inputs file must give, for the active arms.

    They are the data needs that an active arm requires and, for an arm file, the ones that
    `coverage.get_coverage_names` lists. They come from the data need kinds and the
    arms, so no inputs file is read. A data need that no active arm requires is not
    listed, and `compute.compute_data_needs` does not write it.

    Returns
    -------
        The outputs of each inputs file, as `{inputs file: [output file]}`, with no output
        listed twice. An inputs file that must give no outputs is not a key.
    """
    names_by_file: defaultdict[str, list[str]] = defaultdict(list)
    for arm in arms:
        if not arm.is_active():
            continue
        for need_kind in input_data_need.DATA_NEED_KINDS:
            if need_kind.required(arm):
                names_by_file[arm.get_file(need_kind.scope)] += [
                    short_name if group_name is None else f"{group_name}.{short_name}"
                    for group_name, short_name in need_kind.get_names_for_arm(arm)
                ]
        names_by_file[arm.file] += coverage.get_coverage_names(arm.fortificants)
    # Arms can share a file, and a kind can also require a coverage data need
    return {
        inputs_file: [
            layout.get_output_file(name, inputs_file) for name in dict.fromkeys(names)
        ]
        for inputs_file, names in names_by_file.items()
        if names
    }
