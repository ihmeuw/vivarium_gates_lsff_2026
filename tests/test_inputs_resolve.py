import pandas as pd
import pytest

from lsff_utils.data_prep.inputs import DATA_NEED_KINDS, DataNeed
from lsff_utils.data_prep.inputs.resolve import _resolve_file, _resolve_value
from tests.conftest import INDIA_RICE, NIGERIA_WHEAT, edit, load, use_lookup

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


def test_microdata_lookup_gives_age_groups_and_lowercase_sex(inputs_dir):
    use_lookup(
        inputs_dir, ["metric: vehicle_consumption_amount_sd", "units: proportion"], "hces"
    )
    table = _fortifiability(inputs_dir)
    assert list(table.columns) == ["sex", "age_group", "wealth_quintile", "value"]
    assert set(table.sex) == {"female", "male"}
    assert set(table.age_group) == {"0_to_5", "5_to_15"}
    row = table[(table.sex == "female") & (table.age_group == "5_to_15")]
    assert as_dict(row, "wealth_quintile") == {"1": 31, "2": 32, "3": 33, "4": 34, "5": 35}


def test_microdata_lookup_filters_by_age_group_and_sex(inputs_dir):
    use_lookup(
        inputs_dir,
        [
            "metric: vehicle_consumption_amount_sd",
            "sex: male",
            "age_group: 5_to_15",
            "wealth_quintile: 3",
            "units: proportion",
        ],
        "hces",
    )
    table = _fortifiability(inputs_dir)
    assert list(table.columns) == ["value"]
    assert table.value.tolist() == [53]


def test_microdata_lookup_combines_with_a_data_file(inputs_dir):
    """`u5_consumption.sd` takes its mean from a CSV by sex and age group, and its SD
    from an hces lookup. Both tables have the same entries, so they combine."""
    path = inputs_dir / "nigeria/wheat.yaml"
    edit(path, "        sd: nfcms_u5_sd", "        sd: hces.sd")
    edit(
        path,
        "    nfcms_u5_sd:\n      citation: NFCMS 2021, Table 151\n"
        "      file: nigeria_u5_sd.csv\n      units: g/day\n",
        "    hces:\n      values:\n        sd:\n"
        "          metric: vehicle_consumption_amount_sd\n"
        "          wealth_quintile: 3\n          units: g/day\n",
    )
    need = load(inputs_dir)[("nigeria", "wheat")]["u5_consumption.sd"]
    mean = need.parameters["mean"].table
    sd = need.parameters["sd"].table
    assert list(mean.columns) == list(sd.columns) == ["sex", "age_group", "value"]
    assert sd.set_index(["sex", "age_group"]).value.to_dict() == {
        ("female", "0_to_5"): 23,
        ("female", "5_to_15"): 33,
        ("male", "0_to_5"): 43,
        ("male", "5_to_15"): 53,
    }


def test_pregnant_filter_is_not_a_dimension(inputs_dir):
    use_lookup(
        inputs_dir,
        [
            "metric: hemoglobin_mean_disparities",
            "pregnant: not_pregnant",
            "units: proportion",
        ],
        "dhs",
    )
    table = _fortifiability(inputs_dir)
    assert list(table.columns) == ["sex", "age_group", "wealth_quintile", "value"]
    assert set(zip(table.sex, table.age_group)) == {
        ("female", "0_to_5"),
        ("female", "15_to_125"),
        ("male", "0_to_5"),
        ("male", "15_to_125"),
    }


def test_rows_with_one_pregnant_value_need_no_pregnant_filter(inputs_dir):
    use_lookup(
        inputs_dir,
        ["metric: maternal_disorders_incidence_disparities", "units: proportion"],
        "dhs",
    )
    table = _fortifiability(inputs_dir)
    assert list(table.columns) == ["sex", "wealth_quintile", "value"]
    assert set(table.sex) == {"female"}


def _table(need, parameter="value"):
    """The table of one parameter of a resolved data need, by its dimensions."""
    table = need.parameters[parameter].table
    dimensions = [column for column in table.columns if column != "value"]
    return table.set_index(dimensions).value


def test_dhs_location_data_needs_resolve(inputs_dir):
    """The fixture nigeria/location.yaml gives Nigeria's DHS data needs, and each
    resolves to a table of the DHS extract."""
    arm = load(inputs_dir)[("nigeria", "wheat")]
    probabilities = arm["wealth_quintile_probabilities"]
    assert probabilities.path == "nigeria/location.yaml"
    assert _table(probabilities).index.names == ["sex", "age_group", "wealth_quintile"]
    assert len(_table(probabilities)) == 20
    assert _table(arm["birth_weight_disparities"]).to_dict() == {
        "1": 3010,
        "2": 3020,
        "3": 3030,
        "4": 3040,
        "5": 3050,
    }
    pregnant = _table(arm["hemoglobin_pregnant.mean"])
    assert set(pregnant.index.droplevel("wealth_quintile")) == {("female", "15_to_125")}
    assert pregnant[("female", "15_to_125", "3")] == 123
    not_pregnant = _table(arm["hemoglobin_not_pregnant.sd"])
    assert not_pregnant[("male", "15_to_125", "1")] == pytest.approx(14.1)
    assert len(not_pregnant) == 20


def test_hces_arm_data_needs_resolve(inputs_dir):
    """The fixture india/rice.yaml gives the India rice arm's HCES data needs, and each
    resolves to a table of the HCES extract."""
    arm = load(inputs_dir, arms=(NIGERIA_WHEAT, INDIA_RICE))[("india", "rice")]
    mean = _table(arm["consumption.mean"])
    assert mean.index.names == ["sex", "age_group", "wealth_quintile"]
    assert set(mean.index.droplevel("wealth_quintile")) == {
        ("female", "0_to_5"),
        ("female", "15_to_125"),
        ("male", "0_to_5"),
        ("male", "15_to_125"),
    }
    assert mean[("male", "15_to_125", "2")] == 132
    partial_sd = _table(arm["partial_coverage_amount.sd"])
    assert partial_sd[("female", "0_to_5", "1")] == pytest.approx(0.101)
    assert arm["partial_coverage_amount.mean"].path == "india/rice.yaml"
