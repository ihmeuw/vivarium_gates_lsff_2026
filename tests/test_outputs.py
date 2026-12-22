"""Tests of the paths of the data prep outputs."""

import pytest

from lsff_utils.data_prep import layout


def test_output_of_an_arm_file_is_under_its_location_and_vehicle():
    """`fortifiability` of `nigeria/wheat.yaml` is `fortifiability/nigeria/wheat.csv`."""
    path = layout.get_output_file("fortifiability", "nigeria/wheat.yaml")
    assert path == "fortifiability/nigeria/wheat.csv"


def test_output_of_a_location_file_is_under_its_data_need():
    """A data need of `nigeria/location.yaml` is `<name>/nigeria.csv`."""
    path = layout.get_output_file("birth_weight_disparities", "nigeria/location.yaml")
    assert path == "birth_weight_disparities/nigeria.csv"


def test_output_of_the_global_file_is_at_the_top():
    """`bw_effect` of `global.yaml` is `bw_effect.csv`."""
    assert layout.get_output_file("bw_effect", "global.yaml") == "bw_effect.csv"


@pytest.mark.parametrize(
    ("inputs_file", "expected"),
    [
        ("nigeria/wheat.yaml", "consumption/share/nigeria/wheat.csv"),
        ("nigeria/location.yaml", "consumption/share/nigeria.csv"),
        ("global.yaml", "consumption/share.csv"),
    ],
)
def test_output_of_a_data_need_in_a_group_is_under_its_group(inputs_file, expected):
    """`consumption.share` is under `consumption/share/`."""
    assert layout.get_output_file("consumption.share", inputs_file) == expected
