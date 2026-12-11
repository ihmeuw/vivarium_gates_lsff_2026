import pandas as pd
import pytest

from lsff_utils.data_prep.inputs import DATA_NEED_KINDS, DataNeed
from lsff_utils.data_prep.inputs.resolve import resolve_file, resolve_value
from tests.conftest import load

pytestmark = pytest.mark.xfail(reason="not implemented: MIC-7903 inputs loader")

QUINTILES = ["1", "2", "3", "4", "5", "total"]


def as_dict(table, dimension):
    return dict(zip(table[dimension], table["value"]))


def test_single_number_is_one_row_with_no_dimensions():
    table = resolve_value(2.6, scenarios=["intervention"])
    assert list(table.columns) == ["value"]
    assert table["value"].tolist() == [2.6]


def test_quintile_mapping_has_six_string_labels():
    table = resolve_value(
        {1: 16.1, 2: 23.4, 3: 38.2, 4: 49.3, 5: 62.4, "total": 39.0},
        scenarios=["intervention"],
    )
    assert list(table.columns) == ["wealth_quintile", "value"]
    assert as_dict(table, "wealth_quintile") == dict(
        zip(QUINTILES, [16.1, 23.4, 38.2, 49.3, 62.4, 39.0])
    )


def test_sex_mapping_has_two_rows():
    table = resolve_value({"female": 54.8, "male": 56.0}, scenarios=["intervention"])
    assert as_dict(table, "sex") == {"female": 54.8, "male": 56.0}


def test_scenario_mapping_uses_the_arm_scenarios():
    ethiopia_salt = {
        "intervention_25_nrv": 0.9,
        "intervention_100_nrv": 0.9,
        "intervention_45_ppm": 0.8,
    }
    table = resolve_value(ethiopia_salt, scenarios=list(ethiopia_salt))
    assert as_dict(table, "scenario") == ethiopia_salt


def test_file_labels_are_read_as_strings(tmp_path):
    (tmp_path / "data").mkdir()
    female_means = [16.1, 23.4, 38.2, 49.3, 62.4, 39.0]
    male_means = [17.0, 24.8, 40.1, 51.6, 65.0, 41.0]
    pd.DataFrame(
        {
            "wealth_quintile": [1, 2, 3, 4, 5, "total"] * 2,
            "sex": ["female"] * 6 + ["male"] * 6,
            "value": female_means + male_means,
        }
    ).to_csv(tmp_path / "data" / "nigeria_wheat_mean.csv", index=False)

    table = resolve_file(tmp_path, "data/nigeria_wheat_mean.csv")
    assert set(table.columns) == {"wealth_quintile", "sex", "value"}
    assert sorted(table.wealth_quintile.unique()) == sorted(QUINTILES)
    male_two = table[(table.sex == "male") & (table.wealth_quintile == "2")]
    assert male_two.value.item() == 24.8


def test_loaded_need_keeps_values_and_units_as_written(inputs_dir):
    """The loader does not convert units. It passes each value's unit on to `call`."""
    consumption = load(inputs_dir)[("nigeria", "wheat")]["consumption"]
    assert consumption.compute_strategy == "consumer_cv"
    assert set(consumption.parameters) == {"share", "mean", "survey_sd"}
    units = {name: parameter.unit for name, parameter in consumption.parameters.items()}
    assert units == {"share": "%", "mean": "g/day", "survey_sd": "g/day"}

    share = as_dict(consumption.parameters["share"].table, "wealth_quintile")
    mean = as_dict(consumption.parameters["mean"].table, "wealth_quintile")
    survey_sd = as_dict(consumption.parameters["survey_sd"].table, "wealth_quintile")
    assert share["1"] == 19.1
    assert mean["1"] == 16.1
    assert survey_sd["total"] == 32.44


def test_sex_only_value_is_broadcast_across_age_groups(inputs_dir):
    u5 = load(inputs_dir)[("nigeria", "wheat")]["u5_consumption"]
    sd = u5.parameters["sd"].table
    assert set(sd.columns) == {"sex", "age_group", "value"}
    assert len(sd) == 4
    assert set(sd[sd.sex == "female"].value) == {54.8}
    assert set(sd[sd.sex == "male"].value) == {56.0}
    mean = u5.parameters["mean"].table
    assert len(mean) == 4


def test_identity_value_in_the_kind_unit_loads(inputs_dir):
    hb = load(inputs_dir)[("nigeria", "wheat")]["wheat_hb_effect"]
    assert hb.parameters["value"].table["value"].tolist() == [2.08]
    assert hb.parameters["value"].unit == "g/L"


def test_parameters_of_an_unresolved_data_need_raise():
    need = DataNeed.from_fields(
        name="fortifiability",
        kind=DATA_NEED_KINDS[0],
        fields={
            "reason": "Assumed",
            "decider": "research team",
            "date_of_decision": "2026-10-02",
            "compute_strategy": "identity",
            "parameters": {"value": "assumed_all"},
        },
        sources={},
        path="nigeria/wheat.yaml",
        line=1,
    )
    assert str(need.parameter_references["value"]) == "assumed_all"
    with pytest.raises(RuntimeError, match="'fortifiability' in nigeria/wheat.yaml is not"):
        need.parameters
