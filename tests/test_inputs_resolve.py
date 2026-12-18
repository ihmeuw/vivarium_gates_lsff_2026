import pandas as pd
import pytest

from lsff_utils.data_prep.inputs import DATA_NEED_KINDS, DataNeed
from lsff_utils.data_prep.inputs.resolve import _resolve_file, _resolve_value
from tests.conftest import load, use_lookup

QUINTILES = ["1", "2", "3", "4", "5"]


def as_dict(table, dimension):
    return dict(zip(table[dimension], table["value"]))


def test_single_number_is_one_row_with_no_dimensions():
    table = _resolve_value(2.6)
    assert list(table.columns) == ["value"]
    assert table["value"].tolist() == [2.6]


def test_file_labels_are_read_as_strings_and_totals_are_dropped(tmp_path):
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

    table = _resolve_file(tmp_path, "nigeria_wheat_mean.csv")
    assert set(table.columns) == {"wealth_quintile", "sex", "value"}
    assert sorted(table.wealth_quintile.unique()) == sorted(QUINTILES)
    male_two = table[(table.sex == "male") & (table.wealth_quintile == "2")]
    assert male_two.value.item() == 24.8


def test_loaded_need_keeps_values_and_units_as_written(inputs_dir):
    """The loader does not convert units. It passes each value's unit on to `call`."""
    consumption = load(inputs_dir)[("nigeria", "wheat")]["consumption.sd"]
    assert consumption.compute_strategy == "consumer_sd"
    assert set(consumption.parameters) == {"share", "mean", "survey_sd"}
    units = {name: parameter.unit for name, parameter in consumption.parameters.items()}
    assert units == {"share": "%", "mean": "g/day", "survey_sd": "g/day"}

    share = as_dict(consumption.parameters["share"].table, "wealth_quintile")
    mean = as_dict(consumption.parameters["mean"].table, "wealth_quintile")
    survey_sd = as_dict(consumption.parameters["survey_sd"].table, "wealth_quintile")
    assert share["1"] == 19.1
    assert mean["1"] == 16.1
    assert survey_sd["1"] == 13.26
    assert "total" not in survey_sd


def test_sex_only_value_is_broadcast_across_age_groups(inputs_dir):
    u5 = load(inputs_dir)[("nigeria", "wheat")]["u5_consumption.sd"]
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
    kind = next(kind for kind in DATA_NEED_KINDS if kind.name == "fortifiability")
    need = DataNeed.from_fields(
        name="fortifiability",
        kind=kind,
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


def _fortifiability(inputs_dir):
    """The table of the Nigeria wheat fortifiability's one parameter."""
    need = load(inputs_dir)[("nigeria", "wheat")]["fortifiability"]
    return need.parameters["value"].table


def test_quintile_lookup_gives_quintiles_without_total(inputs_dir):
    use_lookup(inputs_dir, ["metric: coverage", "units: proportion"])
    table = _fortifiability(inputs_dir)
    assert list(table.columns) == ["wealth_quintile", "value"]
    assert as_dict(table, "wealth_quintile") == {
        "1": 0.4,
        "2": 0.5,
        "3": 0.5,
        "4": 0.6,
        "5": 0.7,
    }


def test_total_lookup_with_no_year_gives_the_current_national_value(inputs_dir):
    use_lookup(
        inputs_dir, ["metric: coverage", "wealth_quintile: total", "units: proportion"]
    )
    table = _fortifiability(inputs_dir)
    assert list(table.columns) == ["value"]
    assert table.value.tolist() == [0.55]


def test_lookup_year_filter_may_be_a_number(inputs_dir):
    use_lookup(
        inputs_dir,
        ["metric: compliance", "year: 2035", "wealth_quintile: total", "units: proportion"],
    )
    assert _fortifiability(inputs_dir).value.tolist() == [0.9]


def test_lookup_finds_a_value_with_no_vehicle(inputs_dir):
    use_lookup(
        inputs_dir,
        ["metric: inadequate_intake:iron", "wealth_quintile: total", "units: proportion"],
    )
    assert _fortifiability(inputs_dir).value.tolist() == [0.569]
