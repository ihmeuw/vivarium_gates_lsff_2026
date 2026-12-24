import collections
import shutil
from unittest import mock

import pandas as pd
import pytest

from lsff_utils.data_prep.inputs import DATA_NEED_KINDS, InputDataNeed, resolve
from lsff_utils.data_prep.inputs.errors import InputError, Problem, ProblemCollector
from lsff_utils.data_prep.inputs.resolve import _resolve_file, _resolve_value
from lsff_utils.data_prep.strategies import StrategyRegistry
from tests.conftest import INDIA_RICE, NIGERIA_WHEAT, edit, line_of, load, use_lookup

QUINTILES = ["1", "2", "3", "4", "5"]
WHEAT = "nigeria/wheat.yaml"
TWO_QUINTILES = "wealth_quintile,value\n1,19.1\n2,25.3\n"
"""The content of a CSV that is missing the wealth quintiles 3, 4 and 5."""
MISSING_QUINTILES = "is missing wealth quintiles ['3', '4', '5']"
"""What is wrong with a file that holds `TWO_QUINTILES`."""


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
    consumption = load(inputs_dir)["consumption.sd"]
    assert consumption.compute_strategy.name == "consumer_sd"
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


def test_sex_only_value_is_broadcast_across_ages(inputs_dir):
    u5 = load(inputs_dir)["u5_consumption.sd"]
    sd = u5.parameters["sd"].table
    assert set(sd.columns) == {"sex", "age_start", "age_end", "value"}
    assert len(sd) == 4
    assert set(sd[sd.sex == "female"].value) == {54.8}
    assert set(sd[sd.sex == "male"].value) == {56.0}
    mean = u5.parameters["mean"].table
    assert len(mean) == 4


def test_identity_value_in_the_kind_unit_loads(inputs_dir):
    hb = load(inputs_dir, "global.yaml")["wheat_hb_effect"]
    assert hb.parameters["value"].table["value"].tolist() == [2.08]
    assert hb.parameters["value"].unit == "g/L"


def test_parameters_of_an_unresolved_data_need_raise():
    kind = next(kind for kind in DATA_NEED_KINDS if kind.name == "fortifiability")
    need = InputDataNeed.from_fields(
        name="fortifiability",
        kind=kind,
        fields={
            "reason": "Assumed",
            "decider": "research team",
            "date_of_decision": "2026-10-02",
            "compute_strategy": "identity",
            "parameters": {"value": "assumed_all"},
        },
        compute_strategy=StrategyRegistry().get_strategy("identity"),
        sources={},
        path="nigeria/wheat.yaml",
        line=1,
    )
    assert str(need.parameter_references["value"]) == "assumed_all"
    with pytest.raises(RuntimeError, match="'fortifiability' in nigeria/wheat.yaml is not"):
        need.parameters


def _fortifiability(inputs_dir):
    """The table of the Nigeria wheat fortifiability's one parameter."""
    need = load(inputs_dir)["fortifiability"]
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


@pytest.mark.parametrize(
    "sheet, expected", [("Burden x Vehicle Matrix", 0.05), ("Nigeria (stratified)", 0.5)]
)
def test_lookup_source_sheet_filter_chooses_between_two_sheets(inputs_dir, sheet, expected):
    """Two sheets of the fixture give Nigeria wheat compliance for the current year."""
    use_lookup(
        inputs_dir,
        [
            "metric: compliance",
            "wealth_quintile: total",
            f"source_sheet: {sheet}",
            "units: proportion",
        ],
    )
    table = _fortifiability(inputs_dir)
    assert list(table.columns) == ["value"]
    assert table.value.tolist() == [expected]


def test_lookup_finds_a_value_with_no_vehicle(inputs_dir):
    use_lookup(
        inputs_dir,
        ["metric: inadequate_intake:iron", "wealth_quintile: total", "units: proportion"],
    )
    assert _fortifiability(inputs_dir).value.tolist() == [0.569]


def test_microdata_lookup_gives_numeric_ages_and_lowercase_sex(inputs_dir):
    use_lookup(
        inputs_dir, ["metric: vehicle_consumption_amount_sd", "units: proportion"], "hces"
    )
    table = _fortifiability(inputs_dir)
    assert list(table.columns) == ["sex", "age_start", "age_end", "wealth_quintile", "value"]
    assert set(table.sex) == {"female", "male"}
    assert set(zip(table.age_start, table.age_end)) == {(0.0, 5.0), (5.0, 15.0)}
    row = table[(table.sex == "female") & (table.age_start == 5.0)]
    assert as_dict(row, "wealth_quintile") == {"1": 31, "2": 32, "3": 33, "4": 34, "5": 35}


def test_microdata_lookup_filters_by_ages_and_sex(inputs_dir):
    use_lookup(
        inputs_dir,
        [
            "metric: vehicle_consumption_amount_sd",
            "sex: male",
            "age_start: 5",
            "age_end: 15",
            "wealth_quintile: 3",
            "units: proportion",
        ],
        "hces",
    )
    table = _fortifiability(inputs_dir)
    assert list(table.columns) == ["value"]
    assert table.value.tolist() == [53]


def test_microdata_lookup_reads_only_the_extract_of_its_location(inputs_dir):
    """An hces lookup of a Nigeria file gives the values of `nigeria/hces_long.csv`, and still
    works when `india/hces_long.csv` does not exist."""
    extracts = inputs_dir.parent / "extracts"
    india_extract = extracts / "india/hces_long.csv"
    # Give the India extract the Nigeria rows with another value, so that reading it changes
    # the result or gives duplicate rows
    shutil.copy(extracts / "nigeria/hces_long.csv", india_extract)
    edit(india_extract, "Male,5.0,15.0,3,53\n", "Male,5.0,15.0,3,99\n")
    use_lookup(
        inputs_dir,
        [
            "metric: vehicle_consumption_amount_sd",
            "sex: male",
            "age_start: 5",
            "age_end: 15",
            "wealth_quintile: 3",
            "units: proportion",
        ],
        "hces",
    )
    assert _fortifiability(inputs_dir).value.tolist() == [53]

    india_extract.unlink()
    assert _fortifiability(inputs_dir).value.tolist() == [53]


def test_microdata_lookup_combines_with_a_data_file(inputs_dir):
    """`u5_consumption.sd` takes its mean from a CSV by sex and age, and its SD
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
    need = load(inputs_dir)["u5_consumption.sd"]
    mean = need.parameters["mean"].table
    sd = need.parameters["sd"].table
    assert list(mean.columns) == list(sd.columns) == ["sex", "age_start", "age_end", "value"]
    assert sd.set_index(["sex", "age_start", "age_end"]).value.to_dict() == {
        ("female", 0.0, 5.0): 23,
        ("female", 5.0, 15.0): 33,
        ("male", 0.0, 5.0): 43,
        ("male", 5.0, 15.0): 53,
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
    assert list(table.columns) == ["sex", "age_start", "age_end", "wealth_quintile", "value"]
    assert set(zip(table.sex, table.age_start, table.age_end)) == {
        ("female", 0.0, 5.0),
        ("female", 15.0, 125.0),
        ("male", 0.0, 5.0),
        ("male", 15.0, 125.0),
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
    arm = load(inputs_dir, "nigeria/location.yaml")
    probabilities = arm["wealth_quintile_probabilities"]
    assert probabilities.path == "nigeria/location.yaml"
    assert _table(probabilities).index.names == [
        "sex",
        "age_start",
        "age_end",
        "wealth_quintile",
    ]
    assert len(_table(probabilities)) == 20
    assert _table(arm["birth_weight_disparities"]).to_dict() == {
        "1": 3010,
        "2": 3020,
        "3": 3030,
        "4": 3040,
        "5": 3050,
    }
    pregnant = _table(arm["hemoglobin_pregnant.mean"])
    assert set(pregnant.index.droplevel("wealth_quintile")) == {("female", 15.0, 125.0)}
    assert pregnant[("female", 15.0, 125.0, "3")] == 123
    not_pregnant = _table(arm["hemoglobin_not_pregnant.sd"])
    assert not_pregnant[("male", 15.0, 125.0, "1")] == pytest.approx(14.1)
    assert len(not_pregnant) == 20


def test_hces_arm_data_needs_resolve(inputs_dir):
    """The fixture india/rice.yaml gives the India rice arm's HCES data needs, and each
    resolves to a table of the HCES extract."""
    arm = load(inputs_dir, INDIA_RICE.file, (NIGERIA_WHEAT, INDIA_RICE))
    mean = _table(arm["consumption.mean"])
    assert mean.index.names == ["sex", "age_start", "age_end", "wealth_quintile"]
    assert set(mean.index.droplevel("wealth_quintile")) == {
        ("female", 0.0, 5.0),
        ("female", 15.0, 125.0),
        ("male", 0.0, 5.0),
        ("male", 15.0, 125.0),
    }
    assert mean[("male", 15.0, 125.0, "2")] == 132
    partial_sd = _table(arm["partial_coverage_amount.sd"])
    assert partial_sd[("female", 0.0, 5.0, "1")] == pytest.approx(0.101)
    assert arm["partial_coverage_amount.mean"].path == "india/rice.yaml"


# Each source value is read and checked once


def _spy(name):
    """Record each call of a function of the resolve module. The function still runs."""
    return mock.patch.object(resolve, name, wraps=getattr(resolve, name))


def _count_reads(read_csv):
    """The number of times each CSV was read, by file name."""
    return collections.Counter(call.args[0].name for call in read_csv.call_args_list)


def _get_resolve_error(inputs_dir):
    """The InputError of the resolve stage from loading `inputs_dir`, and the data needs
    of the Nigeria wheat arm file as the resolve stage left them, by name."""
    with _spy("resolve_data_needs") as resolve_data_needs:
        with pytest.raises(InputError) as error:
            load(inputs_dir)
    # The error is not one of an earlier stage
    assert resolve_data_needs.call_count == 1
    needs = resolve_data_needs.call_args.args[0]
    return error.value, {need.name: need for need in needs}


def _sort_by_line(problems):
    return sorted(problems, key=lambda problem: problem.line)


def _write_data_file(inputs_dir, name, content):
    (inputs_dir / "data" / name).write_text(content)


def test_file_that_several_parameters_reference_is_read_once(inputs_dir):
    """Loading the sample inputs reads each CSV in the data directory once, also the ones
    that several data needs of a group reference."""
    names = sorted(path.name for path in (inputs_dir / "data").glob("*.csv"))
    # `consumption.share` and `consumption.sd` both reference this file
    assert "nigeria_wheat_share.csv" in names

    with _spy("_read_csv") as read_csv:
        load(inputs_dir)

    assert _count_reads(read_csv) == {name: 1 for name in names}


def test_lookup_that_several_data_needs_reference_is_resolved_once(inputs_dir):
    """Two data needs of a group that reference one lookup value of the group's
    `gates_foundation` source both resolve, with equal tables. The lookup is resolved
    once."""
    path = inputs_dir / WHEAT
    edit(
        path,
        "    other_survey:\n",
        "    gates_foundation:\n      values:\n        coverage:\n"
        "          metric: coverage\n          units: proportion\n"
        "    other_survey:\n",
    )
    # The parameter `share` of `consumption.share` and then of `consumption.sd`
    for _ in range(2):
        edit(
            path,
            "        share: nfcms_2021.share\n",
            "        share: gates_foundation.coverage\n",
        )

    with _spy("_read_csv") as read_csv, _spy("_resolve_lookup") as resolve_lookup:
        arm = load(inputs_dir)

    expected = {"1": 0.4, "2": 0.5, "3": 0.5, "4": 0.6, "5": 0.7}
    for name in ("consumption.share", "consumption.sd"):
        share = arm[name].parameters["share"]
        assert share.unit == "proportion", name
        assert as_dict(share.table, "wealth_quintile") == expected, name
    coverage_lookups = [
        call for call in resolve_lookup.call_args_list if call.args[1]["metric"] == "coverage"
    ]
    assert len(coverage_lookups) == 1
    assert _count_reads(read_csv)["gates_foundation_long.csv"] == 1


def test_every_data_need_that_references_a_bad_source_value_stays_unresolved(inputs_dir):
    """Each data need that references a source value with a problem has no parameters
    after `resolve_data_needs` raises. A data need of the same group that does not
    reference it is resolved."""
    _write_data_file(inputs_dir, "nigeria_wheat_share.csv", TWO_QUINTILES)

    _, needs = _get_resolve_error(inputs_dir)

    # `consumption.share` is the first to reference the file, and `consumption.sd` the
    # second
    for name in ("consumption.share", "consumption.sd"):
        with pytest.raises(RuntimeError, match=f"'{name}' in {WHEAT} is not"):
            needs[name].parameters
    mean = needs["consumption.mean"].parameters
    assert set(mean) == {"value"}
    assert as_dict(mean["value"].table, "wealth_quintile")["1"] == 16.1


def test_bad_source_value_does_not_hide_another_problem_of_a_later_data_need(inputs_dir):
    """A data need whose first parameter references a source value that already has a
    problem still gets the problem of its other parameter's source value reported."""
    # `consumption.share` references `nfcms_2021.share` before `consumption.sd` does.
    # Only the last parameter of `consumption.sd` references `nfcms_2021.sd`
    _write_data_file(inputs_dir, "nigeria_wheat_share.csv", TWO_QUINTILES)
    _write_data_file(inputs_dir, "nigeria_wheat_sd.csv", "wealth_quintile,value\n1,13.26\n")

    error, _ = _get_resolve_error(inputs_dir)

    path = inputs_dir / WHEAT
    assert _sort_by_line(error.problems) == [
        Problem(
            WHEAT,
            line_of(path, "        share:"),
            f"source 'nfcms_2021': file 'nigeria_wheat_share.csv' {MISSING_QUINTILES}",
        ),
        Problem(
            WHEAT,
            line_of(path, "        sd:"),
            "source 'nfcms_2021': file 'nigeria_wheat_sd.csv' is missing wealth quintiles "
            "['2', '3', '4', '5']",
        ),
    ]


def test_equal_source_values_of_two_data_needs_are_each_checked(inputs_dir):
    """Two data needs that are not in a group, each with its own source for the same bad
    CSV, give one problem each, at the line of each source."""
    path = inputs_dir / WHEAT
    _write_data_file(inputs_dir, "nigeria_wheat_concentration.csv", TWO_QUINTILES)
    # The sources of `iron_baseline_concentration` and `folate_baseline_concentration`
    for value in ("40", "2.6"):
        edit(
            path,
            f"      value: {value}\n      units: mcg/g\n",
            "      file: nigeria_wheat_concentration.csv\n      units: mcg/g\n",
        )

    error, _ = _get_resolve_error(inputs_dir)

    what_is_wrong = f"file 'nigeria_wheat_concentration.csv' {MISSING_QUINTILES}"
    # The first `nfcms_2021` is the source of the group `consumption`
    assert _sort_by_line(error.problems) == [
        Problem(
            WHEAT,
            line_of(path, "    nfcms_2021:", 2),
            f"source 'nfcms_2021': {what_is_wrong}",
        ),
        Problem(
            WHEAT,
            line_of(path, "    national_standard:"),
            f"source 'national_standard': {what_is_wrong}",
        ),
    ]


def test_sources_of_one_name_in_two_data_needs_keep_their_own_values(inputs_dir):
    """Two data needs that are not in a group, each with a source named `nfcms_2021`,
    resolve the value of their own source."""
    path = inputs_dir / WHEAT
    # `iron_baseline_concentration` already has a source `nfcms_2021`. Give the source
    # of `folate_baseline_concentration` the same name
    edit(path, "    value: national_standard\n", "    value: nfcms_2021\n")
    edit(path, "    national_standard:\n", "    nfcms_2021:\n")

    arm = load(inputs_dir)

    iron = arm["iron_baseline_concentration"].parameters["value"]
    folate = arm["folate_baseline_concentration"].parameters["value"]
    assert iron.table["value"].tolist() == [40.0]
    assert folate.table["value"].tolist() == [2.6]


def test_scenario_problem_is_reported_for_each_data_need_that_must_not_vary(inputs_dir):
    """A shared file with a `scenario` column gives one problem for each parameter that
    references it, at the line of the parameter, because that problem is the data
    need's."""
    # `consumption.share` and `consumption.sd` both reference `nfcms_2021.share`
    _write_data_file(
        inputs_dir, "nigeria_wheat_share.csv", "scenario,value\nintervention,19.1\n"
    )

    with _spy("_read_csv") as read_csv:
        error, _ = _get_resolve_error(inputs_dir)

    path = inputs_dir / WHEAT
    reference = "        share: nfcms_2021.share"
    assert _sort_by_line(error.problems) == [
        Problem(
            WHEAT,
            line_of(path, reference, 1),
            "'consumption.share' does not vary by scenario",
        ),
        Problem(
            WHEAT, line_of(path, reference, 2), "'consumption.sd' does not vary by scenario"
        ),
    ]
    # The file is still read once
    assert _count_reads(read_csv)["nigeria_wheat_share.csv"] == 1


def test_collector_raises_a_problem_that_is_added_twice_two_times():
    """The collector does not merge equal problems: the InputError holds every problem
    that was added, in the order added, and `count` agrees with it."""
    repeated = Problem(WHEAT, 9, "source 'nfcms_2021': file 'share.csv' has no rows")
    other = Problem("global.yaml", 1, "'wheat_hb_effect' does not vary by scenario")

    with pytest.raises(InputError) as error:
        with ProblemCollector() as problems:
            for problem in (repeated, other, repeated):
                problems.add(problem.path, problem.line, problem.message)
            assert problems.count == 3

    assert error.value.problems == [repeated, other, repeated]
    assert problems.count == len(error.value.problems)
    assert str(error.value).splitlines() == [str(repeated), str(other), str(repeated)]
