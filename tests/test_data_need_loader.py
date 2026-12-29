"""Tests of the reader of the data prep results."""

from pathlib import Path
from typing import get_args

import numpy as np
import pandas as pd
import pytest

from lsff_utils import config_utils, paths
from lsff_utils.data_prep import arms, outputs
from lsff_utils.data_prep.compute import strategies
from lsff_utils.models import data_need_loader

REPO_ROOT = Path(__file__).resolve().parents[1]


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
    monkeypatch.setattr(paths, "DATA_PREP_RESULTS_ROOT", tmp_path)

    def write(path, *lines):
        full_path = tmp_path / path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text("\n".join(lines) + "\n")

    return write


@pytest.fixture
def scenario_config(tmp_path, monkeypatch):
    """A configuration where Nigeria salt has the scenarios `low` and `high`."""
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "config.yaml").write_text(
        "custom_intervention_scenarios:\n  nigeria:\n    salt: [low, high]\n"
    )
    monkeypatch.setattr(config_utils, "CONFIG_DIR", config_dir)


def _get_rows(table, *columns):
    """The rows of a table as sorted tuples, with the columns in the given order."""
    return sorted(table[list(columns)].itertuples(index=False, name=None))


@pytest.mark.parametrize(
    ("place", "expected"),
    [
        (("bw_effect",), "bw_effect.csv"),
        (("birth_weight_disparities", "india"), "birth_weight_disparities/india.csv"),
        (("hemoglobin_pregnant.mean", "india"), "hemoglobin_pregnant/mean/india.csv"),
        (("fortifiability", "nigeria", "wheat"), "fortifiability/nigeria/wheat.csv"),
    ],
)
def test_get_file_gives_the_path_for_each_scope(place, expected):
    """A global, a location and an arm data need each have one file in the results directory,
    at the path that `layout.get_output_file` gives."""
    assert data_need_loader.get_file(*place) == str(paths.DATA_PREP_RESULTS_ROOT / expected)


def test_get_files_gives_the_path_of_each_name():
    """The paths are the ones of `get_file`, in the order of the names."""
    names = ["fortifiability", "consumption.mean"]
    assert data_need_loader.get_files(names, "nigeria", "wheat") == [
        str(paths.DATA_PREP_RESULTS_ROOT / "fortifiability/nigeria/wheat.csv"),
        str(paths.DATA_PREP_RESULTS_ROOT / "consumption/mean/nigeria/wheat.csv"),
    ]


def test_load_converts_the_dimensions(write_result):
    """`female` and `male` become `Female` and `Male`, quintiles are integers, and ages are
    floats."""
    write_result(
        "consumption/mean/india/rice.csv",
        "sex,age_start,age_end,wealth_quintile,value",
        "female,5,15,1,10.5",
        "male,15,125,2,20.25",
    )
    table = data_need_loader.load("consumption.mean", "India", "rice")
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
    table = data_need_loader.load("bw_effect")
    assert list(table.columns) == ["value"]
    assert table["value"].tolist() == [1.67]


def test_load_fails_for_a_missing_file(tmp_path, monkeypatch):
    """The error is `FileNotFoundError`, and names the data need and the path."""
    monkeypatch.setattr(paths, "DATA_PREP_RESULTS_ROOT", tmp_path)
    with pytest.raises(FileNotFoundError) as error:
        data_need_loader.load("consumption.share", "nigeria", "wheat")
    assert "consumption.share" in str(error.value)
    assert str(tmp_path / "consumption/share/nigeria/wheat.csv") in str(error.value)


def test_load_repeats_a_value_for_every_entry_of_a_dimension(write_result):
    """A CSV without `wealth_quintile` gives each of its rows once per quintile, with the same
    value and the same other dimensions."""
    write_result(
        "birth_weight_disparities/india.csv", "sex,value", "female,0.25", "male,0.75"
    )
    table = data_need_loader.load(
        "birth_weight_disparities", "india", dimensions=["wealth_quintile"]
    )
    assert set(table.columns) == {"sex", "wealth_quintile", "value"}
    assert _get_rows(table, "sex", "wealth_quintile", "value") == [
        (sex, quintile, value)
        for sex, value in [("Female", 0.25), ("Male", 0.75)]
        for quintile in [1, 2, 3, 4, 5]
    ]


@pytest.mark.parametrize("location", ["nigeria", "Nigeria"])
def test_load_gives_every_combination_of_two_dimensions(
    write_result, scenario_config, location
):
    """A CSV with one number and two dimensions gives a row for each combination. The
    scenarios are the ones of the location and vehicle, for a location in any case."""
    write_result("fortifiability/nigeria/salt.csv", "value", "0.5")
    table = data_need_loader.load(
        "fortifiability", location, "salt", dimensions=["sex", "scenario"]
    )
    assert _get_rows(table, "sex", "scenario", "value") == [
        ("Female", "high", 0.5),
        ("Female", "low", 0.5),
        ("Male", "high", 0.5),
        ("Male", "low", 0.5),
    ]


def test_load_uses_the_default_scenario(write_result, scenario_config):
    """An arm with no custom scenarios gets the scenario `intervention`."""
    write_result("fortifiability/nigeria/wheat.csv", "value", "0.5")
    table = data_need_loader.load(
        "fortifiability", "nigeria", "wheat", dimensions=["scenario"]
    )
    assert _get_rows(table, "scenario", "value") == [("intervention", 0.5)]


def test_load_keeps_a_dimension_that_the_csv_has(write_result):
    """A CSV that has the dimensions with every entry keeps its rows and values, in any order
    of the entries."""
    rows = [
        (sex, quintile, quintile / 10 + (sex == "male"))
        for sex in ["male", "female"]
        for quintile in [5, 4, 3, 2, 1]
    ]
    write_result(
        "birth_weight_disparities/india.csv",
        "sex,wealth_quintile,value",
        *(f"{sex},{quintile},{value}" for sex, quintile, value in rows),
    )
    table = data_need_loader.load(
        "birth_weight_disparities", "india", dimensions=["wealth_quintile", "sex"]
    )
    assert set(table.columns) == {"sex", "wealth_quintile", "value"}
    assert _get_rows(table, "sex", "wealth_quintile", "value") == sorted(
        (sex.capitalize(), quintile, value) for sex, quintile, value in rows
    )


@pytest.mark.parametrize(
    ("dimension", "entries", "different"),
    [
        pytest.param("sex", ["female"], "Male", id="lacks a sex"),
        pytest.param("wealth_quintile", [1, 2, 3, 4], "5", id="lacks a quintile"),
        pytest.param("wealth_quintile", [0, 1, 2, 3, 4, 5], "0", id="extra quintile"),
        pytest.param("scenario", ["low"], "high", id="lacks a scenario"),
        pytest.param("scenario", ["low", "high", "extreme"], "extreme", id="extra scenario"),
    ],
)
def test_load_fails_when_the_entries_of_a_dimension_differ(
    write_result, scenario_config, dimension, entries, different
):
    """A CSV that lacks an entry, or that has an extra one, raises `ValueError` with the data
    need, the dimension and the entry."""
    write_result(
        "fortifiability/nigeria/salt.csv",
        f"{dimension},value",
        *(f"{entry},0.5" for entry in entries),
    )
    with pytest.raises(ValueError) as error:
        data_need_loader.load("fortifiability", "nigeria", "salt", dimensions=[dimension])
    for text in ("fortifiability", dimension, different):
        assert text in str(error.value)


@pytest.mark.parametrize("dimension", ["age_start", "age_end", "wealth_quintle"])
def test_load_fails_for_a_dimension_without_known_entries(write_result, dimension):
    """An age column or a wrong name in `dimensions` raises `ValueError` with the data need
    and the name."""
    write_result("bw_effect.csv", "value", "1.5")
    with pytest.raises(ValueError) as error:
        data_need_loader.load("bw_effect", dimensions=[dimension])
    for text in ("bw_effect", dimension):
        assert text in str(error.value)


@pytest.mark.parametrize("place", [("bw_effect",), ("bw_effect", "india")])
def test_load_fails_for_scenario_without_a_vehicle(write_result, place):
    """The scenarios depend on the location and vehicle, so `ValueError` names the data need
    and `scenario` if there is no vehicle."""
    write_result("bw_effect.csv", "value", "1.5")
    with pytest.raises(ValueError) as error:
        data_need_loader.load(*place, dimensions=["scenario"])
    for text in ("bw_effect", "scenario", "vehicle"):
        assert text in str(error.value)


def test_the_reader_knows_every_dimension_of_a_data_need():
    """The dimensions that `load` can add, and the age columns, are the dimensions that a data
    need can vary by. A new dimension must be added to both modules."""
    addable = set(get_args(data_need_loader.Dimension))
    assert addable | set(data_need_loader._AGE_COLUMNS) == strategies.DIMENSIONS


def test_committed_results_load_for_every_arm(monkeypatch):
    """Every file that `outputs.get_required_output_files` lists for the real arms is
    committed and has a finite value in every row. This uses the committed results."""
    results_dir = REPO_ROOT / "0100_data_prep" / "results"
    monkeypatch.setattr(paths, "DATA_PREP_RESULTS_ROOT", results_dir)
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
            assert str(results_dir / output_file) == data_need_loader.get_file(
                name, *place_parts
            )
            assert (results_dir / output_file).is_file(), output_file
            table = data_need_loader.load(name, *place_parts)
            assert not table.empty, output_file
            assert np.isfinite(table["value"]).all(), output_file
