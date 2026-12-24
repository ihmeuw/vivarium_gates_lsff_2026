"""The data needs of the committed inputs give the values in today's `results/`.

The old data prep notebooks wrote `0100_data_prep/results/`. These tests show that the YAML
inputs, their extracts and the compute strategies give the same values.

TODO: MIC-7911, remove this module with the old results files.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any
from unittest import mock

import pandas as pd
import pytest

from lsff_utils import config_utils
from lsff_utils.data_prep import arms, coverage
from lsff_utils.data_prep.arms import Arm
from lsff_utils.data_prep.inputs import loader
from lsff_utils.data_prep.inputs.input_data_need import InputDataNeed
from lsff_utils.data_prep.layout import GLOBAL_FILE

REPO_ROOT = Path(__file__).resolve().parents[1]
REAL_CONFIG_DIR = REPO_ROOT / "0050_config"
INPUTS_DIR = REPO_ROOT / "0100_data_prep" / "inputs"
EXTRACTS_DIR = REPO_ROOT / "0100_data_prep" / "extracts"
RESULTS_DIR = REPO_ROOT / "0100_data_prep" / "results"

RELATIVE_TOLERANCE = 1e-9

# The directory of each data need under `<vehicle>/vehicle_consumption/`
CONSUMPTION_DIRECTORIES = {
    "consumption.share": "any",
    "consumption.mean": "amount/mean",
    "consumption.sd": "amount/sd",
    "fortifiability": "fortifiability",
}
# Today's Nigeria amount files hold every age group. The inputs give children under 5 as
# data needs of their own.
U5_CONSUMPTION_DIRECTORIES = {
    "u5_consumption.mean": "amount/mean",
    "u5_consumption.sd": "amount/sd",
}
# The directory of each measure under `baseline_fortification/`
BASELINE_DIRECTORIES = {
    "coverage": "any_coverage",
    "full_coverage": "full_coverage",
    "effectiveness": "effectiveness",
    "concentration": "concentration",
    "effective_coverage": "effective_coverage",
}
# The directory of each measure under `intervention_fortification/`
INTERVENTION_DIRECTORIES = {
    "coverage": "any_coverage",
    "effectiveness": "effectiveness",
    "concentration": "concentration",
    "effective_coverage": "effective_coverage",
}

SAMPLE_NAME = "fortifiability in nigeria/wheat.yaml"
SAMPLE_TODAYS = pd.DataFrame(
    {
        "sex": ["female", "female", "male", "male"],
        "wealth_quintile": ["1", "2", "1", "2"],
        "value": [0.1, 0.2, 0.1, 0.2],
    }
)


def _get_active_arms() -> list[Arm]:
    """The active arms of the real arm list. Fail if there are none."""
    with _use_real_config():
        active_arms = [arm for arm in arms.get_configured_arms() if arm.is_active()]
    # Pytest skips a test that is parametrized with an empty list
    assert active_arms, "the arm list has no active arm"
    return active_arms


def _use_real_config() -> Any:
    """Make `config_utils` read the config directory of this repository.

    `config_utils.CONFIG_DIR` comes from the location of the installed module, which is
    outside the repository when the package is not installed in editable mode, as in CI.
    """
    return mock.patch.object(config_utils, "CONFIG_DIR", REAL_CONFIG_DIR)


ACTIVE_ARMS = _get_active_arms()
ACTIVE_LOCATIONS = sorted({arm.location for arm in ACTIVE_ARMS})


@pytest.mark.parametrize("arm", ACTIVE_ARMS, ids=[arm.file for arm in ACTIVE_ARMS])
def test_arm_data_needs_match_todays_results(arm: Arm) -> None:
    """For every active arm, each data need of its inputs file and each coverage data need
    that is calculated from them equals its file in today's results."""
    needs = _compute_needs(arm.file)
    coverage_needs = coverage.calculate_coverage_needs(needs, arm)
    assert coverage_needs, f"{arm.file} has no calculated coverage data needs"
    for need in [*needs.values(), *coverage_needs]:
        todays = _get_todays_arm_table(arm, need.name)
        check_matches_todays_results(f"{need.name} in {arm.file}", need.table, todays)


@pytest.mark.parametrize("location", ACTIVE_LOCATIONS)
def test_location_data_needs_match_todays_results(location: str) -> None:
    """For every location with an active arm, each data need of `location.yaml` equals its
    file in today's results."""
    inputs_file = f"{location}/location.yaml"
    for need in _compute_needs(inputs_file).values():
        todays = _get_todays_location_table(location, need.name)
        check_matches_todays_results(f"{need.name} in {inputs_file}", need.table, todays)


def test_global_data_needs_match_todays_results() -> None:
    """Each data need of `global.yaml` equals its rows in today's results."""
    for need in _compute_needs(GLOBAL_FILE).values():
        todays = _get_todays_global_table(need.name)
        check_matches_todays_results(f"{need.name} in {GLOBAL_FILE}", need.table, todays)


def test_check_applies_a_value_to_every_entry_of_a_dimension_it_does_not_have() -> None:
    """A table with no `sex` column matches today's table when both sexes have its value, and
    fails when one sex has another value."""
    table = pd.DataFrame({"wealth_quintile": ["1", "2"], "value": [0.1, 0.2]})
    check_matches_todays_results(SAMPLE_NAME, table, SAMPLE_TODAYS)

    one_sex_differs = SAMPLE_TODAYS.assign(value=[0.1, 0.2, 0.1, 0.3])
    with pytest.raises(AssertionError, match=re.escape(SAMPLE_NAME)):
        check_matches_todays_results(SAMPLE_NAME, table, one_sex_differs)


def test_check_fails_for_a_changed_value() -> None:
    """A value that differs by more than the tolerance fails with the name of the data
    need, and a difference below the tolerance does not fail."""
    below = SAMPLE_TODAYS.assign(value=[0.1, 0.2, 0.1, 0.2 * (1 + 1e-10)])
    check_matches_todays_results(SAMPLE_NAME, below, SAMPLE_TODAYS)

    above = SAMPLE_TODAYS.assign(value=[0.1, 0.2, 0.1, 0.2 * (1 + 1e-8)])
    with pytest.raises(AssertionError, match=re.escape(SAMPLE_NAME)):
        check_matches_todays_results(SAMPLE_NAME, above, SAMPLE_TODAYS)


def test_check_fails_for_a_missing_or_extra_entry() -> None:
    """A table without one of today's entries fails, and so does a table with an entry that
    today's table does not have. The message has the name of the data need."""
    fewer_entries = SAMPLE_TODAYS.iloc[:-1]
    with pytest.raises(AssertionError, match=re.escape(SAMPLE_NAME)):
        check_matches_todays_results(SAMPLE_NAME, fewer_entries, SAMPLE_TODAYS)
    with pytest.raises(AssertionError, match=re.escape(SAMPLE_NAME)):
        check_matches_todays_results(SAMPLE_NAME, SAMPLE_TODAYS, fewer_entries)


def test_check_fails_for_a_dimension_that_todays_table_does_not_have() -> None:
    """A table that varies by a dimension that today's table does not have fails, with the
    name of the data need."""
    # The values are the same for both sexes, so only the extra dimension can fail
    todays = pd.DataFrame({"wealth_quintile": ["1", "2"], "value": [0.1, 0.2]})
    with pytest.raises(AssertionError, match=re.escape(SAMPLE_NAME)):
        check_matches_todays_results(SAMPLE_NAME, SAMPLE_TODAYS, todays)


def _compute_needs(inputs_file: str) -> dict[str, InputDataNeed]:
    """Load and compute the data needs of a committed inputs file. Fail if it has none."""
    with _use_real_config():
        needs = loader.load_inputs(INPUTS_DIR, inputs_file, EXTRACTS_DIR)
    assert needs, f"{inputs_file} has no data needs"
    for need in needs.values():
        need.compute()
    return needs


def _get_todays_arm_table(arm: Arm, name: str) -> pd.DataFrame:
    """Today's values of a data need of an arm. Fail if the name has no file.

    A table from several files has a dimension for them: `scenario`, or `fortificant` for
    the partial coverage amount, which is the same for every fortificant.
    """
    location, vehicle = arm.location, arm.vehicle

    if name in CONSUMPTION_DIRECTORIES:
        directory = CONSUMPTION_DIRECTORIES[name]
        path = f"{vehicle}/vehicle_consumption/{directory}/{location}.csv"
        table = _read_todays_file(name, path)
        if location == "nigeria" and name in ("consumption.mean", "consumption.sd"):
            table = table[table["age_start"] != 0]
        return table

    if location == "nigeria" and name in U5_CONSUMPTION_DIRECTORIES:
        directory = U5_CONSUMPTION_DIRECTORIES[name]
        path = f"{vehicle}/vehicle_consumption/{directory}/{location}.csv"
        table = _read_todays_file(name, path)
        return table[table["age_start"] == 0]

    if name in ("partial_coverage_amount.mean", "partial_coverage_amount.sd"):
        directory = f"baseline_fortification/{name.replace('.', '/')}"
        tables = []
        for fortificant in arm.fortificants:
            path = f"{fortificant}/{vehicle}/{directory}/{location}.csv"
            tables.append(_read_todays_file(name, path).assign(fortificant=fortificant))
        return pd.concat(tables, ignore_index=True)

    for fortificant in arm.fortificants:
        for measure, directory in BASELINE_DIRECTORIES.items():
            if name == f"{fortificant}_baseline_{measure}":
                stage = f"{fortificant}/{vehicle}/baseline_fortification"
                return _read_todays_file(name, f"{stage}/{directory}/{location}.csv")
        for measure, directory in INTERVENTION_DIRECTORIES.items():
            if name == f"{fortificant}_intervention_{measure}":
                tables = []
                for scenario in arm.scenarios:
                    stage = f"{fortificant}/{vehicle}/{scenario}/intervention_fortification"
                    table = _read_todays_file(name, f"{stage}/{directory}/{location}.csv")
                    tables.append(table.assign(scenario=scenario))
                return pd.concat(tables, ignore_index=True)

    pytest.fail(f"{name} in {arm.file}: no file of today's results is known for it")


def _get_todays_location_table(location: str, name: str) -> pd.DataFrame:
    """Today's values of a data need of a location. Fail if the name has no file."""
    if name in ("birth_weight_disparities", "maternal_disorders_incidence_disparities"):
        return _read_todays_file(name, f"{name}/{location}.csv")

    for pregnant in ("pregnant", "not_pregnant"):
        if name == f"wealth_quintile_probabilities_{pregnant}":
            wide = _read_todays_file(name, f"wealth_quintile_probabilities/{location}.csv")
            table = wide.melt(
                id_vars=["sex", "age_start", "age_end", "pregnant"],
                var_name="wealth_quintile",
                value_name="value",
            )
        elif name == f"hemoglobin_{pregnant}.mean":
            table = _read_todays_file(name, f"hemoglobin/mean_disparities/{location}.csv")
        elif name == f"hemoglobin_{pregnant}.sd":
            table = _read_todays_file(name, f"hemoglobin/sd_disparities/{location}.csv")
        else:
            continue
        return table[table["pregnant"] == pregnant].drop(columns="pregnant")

    pytest.fail(f"{name} in {location}/location.yaml: no file of today's results is known")


def _get_todays_global_table(name: str) -> pd.DataFrame:
    """Today's values of a data need of `global.yaml`. Fail if the name has no file."""
    if name == "bw_effect":
        # Keep `vehicle_name` as a dimension, so that the value must match every vehicle
        return pd.read_csv(RESULTS_DIR / "iron" / "fortification_birthweight_effects.csv")
    if name.endswith("_hb_effect"):
        effects = pd.read_csv(RESULTS_DIR / "iron" / "fortification_hemoglobin_effects.csv")
        is_vehicle = effects["vehicle_name"] == name.removesuffix("_hb_effect")
        return effects[is_vehicle].drop(columns="vehicle_name")
    pytest.fail(f"{name} in {GLOBAL_FILE}: no file of today's results is known for it")


def _read_todays_file(name: str, path: str) -> pd.DataFrame:
    """A file of today's results, in the forms of a data need's table.

    `path` is relative to the results directory. Fail if the file does not exist.
    """
    assert (RESULTS_DIR / path).is_file(), f"{name}: today's results have no file {path}"
    table = pd.read_csv(RESULTS_DIR / path).drop(columns="vehicle_name", errors="ignore")
    if "sex" in table.columns:
        table["sex"] = table["sex"].str.lower()
    for column in ("age_start", "age_end"):
        if column in table.columns:
            table[column] = table[column].astype(float)
    if "wealth_quintile" in table.columns:
        table["wealth_quintile"] = table["wealth_quintile"].astype(str)
    return table


def check_matches_todays_results(
    name: str, table: pd.DataFrame, todays: pd.DataFrame
) -> None:
    """Fail unless a data need's table gives the values of today's results.

    Both tables have dimension columns and `value`. Today's table can have a dimension that
    the data need's table does not have, such as `sex`. The data need's value then applies
    to every entry of it. The entries of every other dimension must be the same in the two
    tables, and the values must be equal to a relative tolerance of 1e-9.

    `name` is the data need and its inputs file. Every failure message has it.
    """
    for label, checked in (("the data need's table", table), ("today's table", todays)):
        assert "value" in checked.columns, f"{name}: {label} has no value column"
        assert not checked.empty, f"{name}: {label} has no rows"
        assert not checked.isna().any(axis=None), f"{name}: {label} has a blank or NaN cell"

    dimensions = [column for column in table.columns if column != "value"]
    todays_dimensions = [column for column in todays.columns if column != "value"]
    extra_dimensions = [column for column in dimensions if column not in todays_dimensions]
    assert not extra_dimensions, f"{name}: today's table does not vary by {extra_dimensions}"

    rows = table.to_dict("records")
    todays_rows = todays.to_dict("records")
    values = {tuple(row[column] for column in dimensions): row["value"] for row in rows}
    assert len(values) == len(rows), f"{name}: the data need's table repeats an entry"
    distinct = {tuple(row[column] for column in todays_dimensions) for row in todays_rows}
    assert len(distinct) == len(todays_rows), f"{name}: today's table repeats an entry"

    expected_entries = {tuple(row[column] for column in dimensions) for row in todays_rows}
    missing = sorted(expected_entries - set(values), key=str)
    extra = sorted(set(values) - expected_entries, key=str)
    assert not missing, f"{name}: the data need has no value for {dimensions} {missing}"
    assert not extra, f"{name}: today's table has no value for {dimensions} {extra}"

    different = []
    for row in todays_rows:
        value = values[tuple(row[column] for column in dimensions)]
        if not math.isclose(value, row["value"], rel_tol=RELATIVE_TOLERANCE, abs_tol=0.0):
            entry = {column: row[column] for column in todays_dimensions}
            different.append(f"{entry} is {value}, and today it is {row['value']}")
    assert not different, f"{name}: {'; '.join(different)}"
