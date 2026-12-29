"""Tests of the paths of the data prep outputs."""

from pathlib import Path

import pytest

from lsff_utils import config_utils
from lsff_utils.data_prep import arms, layout, outputs
from lsff_utils.data_prep.arms import Arm
from lsff_utils.data_prep.inputs import DataNeedGroupKind, DataNeedKind, input_data_need
from lsff_utils.data_prep.layout import Scope
from tests.conftest import NIGERIA_WHEAT, TEST_KINDS

REAL_CONFIG_DIR = Path(__file__).resolve().parents[1] / "0050_config"
NIGERIA_RICE = Arm("nigeria", "rice", ("iron",), ("intervention",))
LOCATION_KIND = DataNeedKind(
    short_name="birth_weight_disparities", _scope=Scope.LOCATION, unit="ratio"
)


@pytest.fixture
def real_arms(monkeypatch: pytest.MonkeyPatch) -> list[Arm]:
    """The arms that the real arm list configures, including `none` arms.

    The config directory comes from the location of this file, because the installed module
    can be outside the repository, as in CI.
    """
    monkeypatch.setattr(config_utils, "CONFIG_DIR", REAL_CONFIG_DIR)
    return arms.get_configured_arms()


@pytest.fixture
def use_kinds(monkeypatch):
    """A function that makes the test kinds and any more kinds the configured ones.

    The location kinds of the test kinds are left out, so each test gives its own.
    """
    kinds = [kind for kind in TEST_KINDS if kind.scope != Scope.LOCATION]

    def use(*more_kinds):
        monkeypatch.setattr(input_data_need, "DATA_NEED_KINDS", [*kinds, *more_kinds])

    return use


def list_coverage_files(place, *fortificants):
    """The paths of the coverage data needs of an arm, such as the one at `nigeria/wheat`."""
    names = [
        f"{fortificant}_{name}"
        for fortificant in fortificants
        for name in (
            "baseline_full_coverage",
            "baseline_effective_coverage",
            "intervention_effective_coverage",
        )
    ]
    names += ["partial_coverage_amount/mean", "partial_coverage_amount/sd"]
    return {f"{name}/{place}.csv" for name in names}


@pytest.mark.parametrize(
    ("location", "vehicle", "expected"),
    [
        ("nigeria", "wheat", "nigeria/wheat.yaml"),
        ("Nigeria", "wheat", "nigeria/wheat.yaml"),
        ("nigeria", None, "nigeria/location.yaml"),
        ("Nigeria", None, "nigeria/location.yaml"),
        (None, None, "global.yaml"),
    ],
)
def test_inputs_file_is_the_one_of_the_location_and_vehicle(location, vehicle, expected):
    """A vehicle gives the arm file, a location alone gives its location file, and neither
    gives the global file. The location can be in any case."""
    assert layout.get_inputs_file(location, vehicle) == expected


def test_inputs_file_fails_for_a_vehicle_without_a_location():
    """A vehicle with no location raises `ValueError`, and the message has the vehicle."""
    with pytest.raises(ValueError, match="wheat"):
        layout.get_inputs_file(vehicle="wheat")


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


def test_required_outputs_hold_the_required_data_needs_of_each_file(use_kinds):
    """Each file has the outputs of the kinds that its arms require, with names filled in."""
    use_kinds(LOCATION_KIND)
    required = outputs.get_required_output_files([NIGERIA_WHEAT])
    assert set(required) == {"nigeria/wheat.yaml", "nigeria/location.yaml", "global.yaml"}
    assert required["nigeria/location.yaml"] == ["birth_weight_disparities/nigeria.csv"]
    assert required["global.yaml"] == ["wheat_hb_effect.csv"]
    # No arm requires the intervention coverage of the test kinds, so it is not here
    data_need_files = set(required["nigeria/wheat.yaml"]) - list_coverage_files(
        "nigeria/wheat", "iron", "folate"
    )
    assert data_need_files == {
        "consumption/share/nigeria/wheat.csv",
        "consumption/mean/nigeria/wheat.csv",
        "consumption/sd/nigeria/wheat.csv",
        "u5_consumption/mean/nigeria/wheat.csv",
        "u5_consumption/sd/nigeria/wheat.csv",
        "fortifiability/nigeria/wheat.csv",
        "iron_baseline_concentration/nigeria/wheat.csv",
        "folate_baseline_concentration/nigeria/wheat.csv",
    }


def test_required_outputs_of_an_arm_file_hold_the_coverage_outputs(use_kinds):
    """An arm file has every name of `get_coverage_names`, even if no kind gives it."""
    use_kinds()
    required = outputs.get_required_output_files([NIGERIA_WHEAT, NIGERIA_RICE])
    wheat_files = list_coverage_files("nigeria/wheat", "iron", "folate")
    assert wheat_files <= set(required["nigeria/wheat.yaml"])
    # Rice has no folate in this arm
    assert list_coverage_files("nigeria/rice", "iron") <= set(required["nigeria/rice.yaml"])
    assert not any("folate" in path for path in required["nigeria/rice.yaml"])


def test_required_outputs_are_listed_once(use_kinds):
    """An output that two arms require in a shared file, or that is both required and a coverage data need, is listed once."""
    use_kinds(
        LOCATION_KIND,
        DataNeedKind(short_name="bw_effect", _scope=Scope.GLOBAL, unit="ratio"),
        DataNeedKind(short_name="{fortificant}_baseline_full_coverage", unit="proportion"),
        DataNeedKind(
            short_name="mean",
            group_kind=DataNeedGroupKind(name="partial_coverage_amount"),
            unit="proportion",
        ),
    )
    required = outputs.get_required_output_files([NIGERIA_WHEAT, NIGERIA_RICE])
    assert required["nigeria/location.yaml"] == ["birth_weight_disparities/nigeria.csv"]
    assert required["global.yaml"].count("bw_effect.csv") == 1
    wheat = required["nigeria/wheat.yaml"]
    assert wheat.count("iron_baseline_full_coverage/nigeria/wheat.csv") == 1
    assert wheat.count("partial_coverage_amount/mean/nigeria/wheat.csv") == 1
    for output_files in required.values():
        assert len(output_files) == len(set(output_files))


def test_required_outputs_leave_out_inactive_arms(use_kinds):
    """An arm whose `run_through` is `none` has no entry and adds nothing to shared files."""
    use_kinds(LOCATION_KIND)
    inactive_arms = [
        Arm("nigeria", "rice", ("iron",), ("intervention",), run_through="none"),
        Arm("india", "salt", ("iron",), ("intervention",), run_through="none"),
    ]
    required = outputs.get_required_output_files([NIGERIA_WHEAT, *inactive_arms])
    assert set(required) == {"nigeria/wheat.yaml", "nigeria/location.yaml", "global.yaml"}
    assert required["nigeria/location.yaml"] == ["birth_weight_disparities/nigeria.csv"]
    assert required["global.yaml"] == ["wheat_hb_effect.csv"]


def test_file_with_no_required_outputs_is_not_a_key(use_kinds):
    """A location file that must give nothing, and a global file that no arm needs, are not keys."""
    use_kinds(
        DataNeedKind(
            short_name="birth_weight_disparities",
            _scope=Scope.LOCATION,
            unit="ratio",
            required=lambda arm: False,
        )
    )
    # Only arms with iron need the global file
    salt = Arm("nigeria", "salt", ("folate",), ("intervention",))
    assert set(outputs.get_required_output_files([salt])) == {"nigeria/salt.yaml"}


def test_required_outputs_of_every_configured_arm_do_not_overlap(real_arms):
    """For the real arm list and kinds, no output path is given by two inputs files."""
    required = outputs.get_required_output_files(real_arms)
    assert {arm.file for arm in real_arms if arm.is_active()} <= set(required)
    paths = [path for output_files in required.values() for path in output_files]
    assert len(paths) == len(set(paths))


def test_microdata_files_are_in_the_directory_of_their_location():
    """The survey `dhs` and the location `nigeria` give `nigeria/dhs.csv` for the extract
    and `nigeria/dhs_sources.json` for the record."""
    assert layout.get_microdata_extract_file("dhs", "nigeria") == "nigeria/dhs.csv"
    assert layout.get_microdata_record_file("dhs", "nigeria") == "nigeria/dhs_sources.json"


def test_folate_data_needs_are_required_where_they_are_used(real_arms):
    """`folic_acid_to_dfe` is required when an arm has folate, and `folate_intake` is required
    for every location with a folate arm."""
    required = outputs.get_required_output_files(real_arms)
    assert "folic_acid_to_dfe.csv" in required["global.yaml"]
    folate_intake_files = {
        inputs_file: [path for path in output_files if path.startswith("folate_intake")]
        for inputs_file, output_files in required.items()
    }
    assert {file: paths for file, paths in folate_intake_files.items() if paths} == {
        f"{location}/location.yaml": [f"folate_intake/{location}.csv"]
        for location in ("ethiopia", "india", "nigeria")
    }

    iron_arm = Arm("india", "salt", ("iron",), ("intervention",))
    iron_required = outputs.get_required_output_files([iron_arm])
    assert "folic_acid_to_dfe.csv" not in iron_required["global.yaml"]
    assert "folate_intake/india.csv" not in iron_required["india/location.yaml"]
    folate_arm = Arm("nigeria", "salt", ("folate",), ("intervention",))
    folate_required = outputs.get_required_output_files([folate_arm])
    assert folate_required["global.yaml"] == ["folic_acid_to_dfe.csv"]
