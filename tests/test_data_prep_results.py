"""Tests of the reader of the data prep results."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from lsff_utils import config_utils, data_prep_results, paths
from lsff_utils.data_prep import arms, outputs

REPO_ROOT = Path(__file__).resolve().parents[1]
RESULTS = "0100_data_prep/results"


@pytest.fixture(autouse=True)
def real_config(monkeypatch):
    """Use the real arm list.

    The config directory comes from the location of this file, because the installed module
    can be outside the repository, as in CI.
    """
    monkeypatch.setattr(config_utils, "CONFIG_DIR", REPO_ROOT / "0050_config")


@pytest.fixture
def write_result(tmp_path, monkeypatch):
    """A function that writes a CSV to a results directory that the reader uses."""
    monkeypatch.setattr(paths, "REPO_ROOT", tmp_path)

    def write(path, *lines):
        full_path = tmp_path / RESULTS / path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text("\n".join(lines) + "\n")

    return write


def _get_rows(table, *columns):
    """The rows of a table as sorted tuples, with the columns in the given order."""
    return sorted(table[list(columns)].itertuples(index=False, name=None))


def test_get_files_gives_the_path_for_each_scope():
    """A global, a location and an arm data need each have one file under
    `0100_data_prep/results/`, at the path that `layout.get_output_file` gives."""
    assert data_prep_results.get_files("bw_effect") == [f"{RESULTS}/bw_effect.csv"]
    assert data_prep_results.get_files("birth_weight_disparities", "india") == [
        f"{RESULTS}/birth_weight_disparities/india.csv"
    ]
    assert data_prep_results.get_files("hemoglobin_pregnant.mean", "india") == [
        f"{RESULTS}/hemoglobin_pregnant/mean/india.csv"
    ]
    assert data_prep_results.get_files("fortifiability", "nigeria", "wheat") == [
        f"{RESULTS}/fortifiability/nigeria/wheat.csv"
    ]


def test_get_files_accepts_a_location_in_any_case():
    """`Nigeria` and `nigeria` give the same files."""
    for location in ("Nigeria", "nigeria"):
        assert data_prep_results.get_files("fortifiability", location, "wheat") == [
            f"{RESULTS}/fortifiability/nigeria/wheat.csv"
        ]
        assert data_prep_results.get_files("consumption.mean", location, "wheat") == [
            f"{RESULTS}/consumption/mean/nigeria/wheat.csv",
            f"{RESULTS}/u5_consumption/mean/nigeria/wheat.csv",
        ]


@pytest.mark.parametrize("vehicle", ["bouillon", "rice", "salt", "wheat"])
def test_get_files_adds_the_under_5_file_for_a_nigeria_arm(vehicle):
    """`consumption.mean` and `consumption.sd` of a Nigeria arm have a second file, the
    `u5_consumption` one. `consumption.share` has one file."""
    assert data_prep_results.get_files("consumption.mean", "nigeria", vehicle) == [
        f"{RESULTS}/consumption/mean/nigeria/{vehicle}.csv",
        f"{RESULTS}/u5_consumption/mean/nigeria/{vehicle}.csv",
    ]
    assert data_prep_results.get_files("consumption.sd", "nigeria", vehicle) == [
        f"{RESULTS}/consumption/sd/nigeria/{vehicle}.csv",
        f"{RESULTS}/u5_consumption/sd/nigeria/{vehicle}.csv",
    ]
    assert data_prep_results.get_files("consumption.share", "nigeria", vehicle) == [
        f"{RESULTS}/consumption/share/nigeria/{vehicle}.csv"
    ]


@pytest.mark.parametrize("vehicle", ["rice", "salt", "wheat"])
def test_get_files_gives_one_file_for_an_arm_with_no_under_5_data_need(vehicle):
    """`consumption.mean` of an India arm has one file."""
    assert data_prep_results.get_files("consumption.mean", "india", vehicle) == [
        f"{RESULTS}/consumption/mean/india/{vehicle}.csv"
    ]


def test_get_files_fails_for_a_vehicle_without_a_location():
    """A vehicle with no location raises `ValueError`."""
    with pytest.raises(ValueError):
        data_prep_results.get_files("fortifiability", vehicle="wheat")


def test_load_converts_the_dimensions(write_result):
    """`female` and `male` become `Female` and `Male`, quintiles are integers, and ages are
    floats."""
    write_result(
        "consumption/mean/india/rice.csv",
        "sex,age_start,age_end,wealth_quintile,value",
        "female,5,15,1,10.5",
        "male,15,125,2,20.25",
    )
    table = data_prep_results.load("consumption.mean", "India", "rice")
    columns = ["sex", "age_start", "age_end", "wealth_quintile", "value"]
    assert set(table.columns) == set(columns)
    assert _get_rows(table, *columns) == [
        ("Female", 5.0, 15.0, 1, 10.5),
        ("Male", 15.0, 125.0, 2, 20.25),
    ]
    assert pd.api.types.is_integer_dtype(table["wealth_quintile"])
    assert pd.api.types.is_float_dtype(table["age_start"])
    assert pd.api.types.is_float_dtype(table["age_end"])


def test_load_gives_only_the_stored_dimensions(write_result):
    """A file that holds one number gives a table with one row and only `value`."""
    write_result("bw_effect.csv", "value", "1.67")
    table = data_prep_results.load("bw_effect")
    assert list(table.columns) == ["value"]
    assert table["value"].tolist() == [1.67]


def test_load_joins_the_two_consumption_files(write_result):
    """The mean consumption of a Nigeria arm has the rows of ages under 5 and of ages from 5
    years, with no row lost or repeated."""
    header = "sex,age_start,age_end,wealth_quintile,value"
    write_result(
        "consumption/mean/nigeria/wheat.csv",
        header,
        "female,5,15,1,10.0",
        "female,5,15,2,20.0",
        "male,5,15,1,30.0",
        "male,5,15,2,40.0",
    )
    write_result(
        "u5_consumption/mean/nigeria/wheat.csv",
        header,
        "female,0,5,1,1.0",
        "female,0,5,2,2.0",
        "male,0,5,1,3.0",
        "male,0,5,2,4.0",
    )
    table = data_prep_results.load("consumption.mean", "nigeria", "wheat")
    columns = ["sex", "age_start", "age_end", "wealth_quintile", "value"]
    assert set(table.columns) == set(columns)
    assert _get_rows(table, *columns) == [
        ("Female", 0.0, 5.0, 1, 1.0),
        ("Female", 0.0, 5.0, 2, 2.0),
        ("Female", 5.0, 15.0, 1, 10.0),
        ("Female", 5.0, 15.0, 2, 20.0),
        ("Male", 0.0, 5.0, 1, 3.0),
        ("Male", 0.0, 5.0, 2, 4.0),
        ("Male", 5.0, 15.0, 1, 30.0),
        ("Male", 5.0, 15.0, 2, 40.0),
    ]
    assert table.index.is_unique


def test_load_fails_for_a_missing_file(tmp_path, monkeypatch):
    """The error is `FileNotFoundError`, and names the data need and the path."""
    monkeypatch.setattr(paths, "REPO_ROOT", tmp_path)
    with pytest.raises(FileNotFoundError) as error:
        data_prep_results.load("consumption.share", "nigeria", "wheat")
    assert "consumption.share" in str(error.value)
    assert f"{RESULTS}/consumption/share/nigeria/wheat.csv" in str(error.value)


def test_expand_repeats_a_value_for_every_entry():
    """A table without the dimension has each of its rows once per entry, with the same
    value and the same other dimensions. The input table does not change."""
    table = pd.DataFrame({"sex": ["Female", "Male"], "value": [0.25, 0.75]})
    original = table.copy()
    expanded = data_prep_results.expand(table, "wealth_quintile", [1, 2, 3])
    assert set(expanded.columns) == {"sex", "wealth_quintile", "value"}
    assert _get_rows(expanded, "sex", "wealth_quintile", "value") == [
        ("Female", 1, 0.25),
        ("Female", 2, 0.25),
        ("Female", 3, 0.25),
        ("Male", 1, 0.75),
        ("Male", 2, 0.75),
        ("Male", 3, 0.75),
    ]
    pd.testing.assert_frame_equal(table, original)


def test_expand_keeps_a_table_that_has_the_dimension():
    """A table that has the dimension with exactly the entries keeps its rows and values."""
    table = pd.DataFrame(
        {
            "sex": ["Female", "Female", "Male", "Male"],
            "wealth_quintile": [1, 2, 1, 2],
            "value": [0.1, 0.2, 0.3, 0.4],
        }
    )
    original = table.copy()
    # The order of the entries does not matter
    expanded = data_prep_results.expand(table, "wealth_quintile", [2, 1])
    assert set(expanded.columns) == {"sex", "wealth_quintile", "value"}
    assert _get_rows(expanded, "sex", "wealth_quintile", "value") == [
        ("Female", 1, 0.1),
        ("Female", 2, 0.2),
        ("Male", 1, 0.3),
        ("Male", 2, 0.4),
    ]
    pd.testing.assert_frame_equal(table, original)


@pytest.mark.parametrize(
    "entries",
    [
        pytest.param(["low", "high", "extreme"], id="table lacks an entry"),
        pytest.param(["low"], id="table has an extra entry"),
    ],
)
def test_expand_fails_when_the_entries_differ(entries):
    """A table that lacks an entry, or that has an extra one, raises `ValueError` with the
    dimension and the entry."""
    table = pd.DataFrame({"scenario": ["low", "high"], "value": [0.1, 0.2]})
    (different,) = {"low", "high"} ^ set(entries)
    with pytest.raises(ValueError) as error:
        data_prep_results.expand(table, "scenario", entries)
    assert "scenario" in str(error.value)
    assert different in str(error.value)


def test_committed_results_load_for_every_arm(monkeypatch):
    """Every file that `outputs.get_required_output_files` lists for the real arms is
    committed and has a finite value in every row. This uses the committed results."""
    monkeypatch.setattr(paths, "REPO_ROOT", REPO_ROOT)
    required = outputs.get_required_output_files(arms.get_configured_arms())
    assert required
    for inputs_file, output_files in required.items():
        # The place is empty for the global file, `india` for a location file and
        # `india/rice` for an arm file
        place = inputs_file.removesuffix("global.yaml")
        place = place.removesuffix("/location.yaml").removesuffix(".yaml")
        place_parts = place.split("/") if place else []
        for output_file in output_files:
            name_path = output_file.removesuffix(".csv")
            name_path = name_path.removesuffix(f"/{place}") if place else name_path
            name = name_path.replace("/", ".")
            assert f"{RESULTS}/{output_file}" in data_prep_results.get_files(
                name, *place_parts
            )
            assert (REPO_ROOT / RESULTS / output_file).is_file(), output_file
            table = data_prep_results.load(name, *place_parts)
            assert not table.empty, output_file
            assert np.isfinite(table["value"]).all(), output_file


def test_load_rejects_two_csvs_with_different_columns(write_result):
    """For an arm with an under-5 CSV, `load` raises a `ValueError` if only one of the two
    CSVs has a `sex` column."""
    write_result(
        "consumption/mean/nigeria/wheat.csv",
        "age_start,age_end,sex,wealth_quintile,value",
        "15,50,female,1,3.0",
    )
    write_result(
        "u5_consumption/mean/nigeria/wheat.csv",
        "age_start,age_end,wealth_quintile,value",
        "0,5,1,1.0",
    )
    with pytest.raises(ValueError, match="consumption.mean"):
        data_prep_results.load("consumption.mean", "nigeria", "wheat")
