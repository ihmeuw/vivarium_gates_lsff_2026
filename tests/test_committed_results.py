"""The committed files in `0100_data_prep/results/` are the ones that the committed inputs give."""

from pathlib import Path
from unittest import mock

import pandas as pd
import pytest

from lsff_utils import config_utils, results_check
from lsff_utils.data_prep import arms, compute, outputs

# The checkout comes from the location of this file, because the installed module can be
# outside the repository, as in CI
REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_PREP_DIR = REPO_ROOT / "0100_data_prep"
RESULTS_DIR = DATA_PREP_DIR / "results"

RELATIVE_TOLERANCE = 1e-9


@pytest.fixture(scope="module")
def computed_dir(tmp_path_factory):
    """A results directory that is computed from the committed inputs."""
    outputs_dir = tmp_path_factory.mktemp("results")
    with mock.patch.object(config_utils, "CONFIG_DIR", REPO_ROOT / "0050_config"):
        required = outputs.get_required_output_files(arms.get_configured_arms())
        assert required, "the arm list has no active arm"
        for inputs_file, output_files in required.items():
            compute.compute_data_needs(
                DATA_PREP_DIR / "inputs",
                inputs_file,
                DATA_PREP_DIR / "extracts",
                outputs_dir,
                [outputs_dir / output_file for output_file in output_files],
            )
    return outputs_dir


def _list_csvs(directory):
    """The paths of the CSVs in a directory, relative to it."""
    return {path.relative_to(directory).as_posix() for path in directory.rglob("*.csv")}


def test_committed_results_match_the_inputs(computed_dir):
    """For every active arm of the real arm list, computing each inputs file gives the same
    tables as the committed files, to a relative tolerance of 1e-9. The message names each
    file that differs."""
    problems = []
    for path in sorted(_list_csvs(computed_dir)):
        if not (RESULTS_DIR / path).is_file():
            problems.append(f"{path}: not committed")
            continue
        try:
            pd.testing.assert_frame_equal(
                pd.read_csv(RESULTS_DIR / path),
                pd.read_csv(computed_dir / path),
                check_exact=False,
                rtol=RELATIVE_TOLERANCE,
                atol=0,
            )
        except AssertionError as error:
            problems.append(f"{path}: {error}")
    assert not problems, "the committed results differ from the inputs:\n" + "\n".join(
        problems
    )


def test_no_committed_result_is_left_over(computed_dir):
    """Every CSV in the results directory is one that the committed inputs give."""
    left_over = sorted(_list_csvs(RESULTS_DIR) - _list_csvs(computed_dir))
    assert not left_over, f"no committed input gives these files: {left_over}"


def test_committed_results_pass_the_results_check():
    """`results_check.check_files` finds no problem in the committed files."""
    files = sorted(RESULTS_DIR.rglob("*.csv"))
    assert files
    assert results_check.check_files(files) == []
