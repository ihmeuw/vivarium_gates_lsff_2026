"""Tests of the coverage data needs of an arm."""

import re
from pathlib import Path

import pandas as pd
import pytest

from lsff_utils.data_prep.arms import Arm
from lsff_utils.data_prep.compute import coverage
from lsff_utils.data_prep.data_need import DataNeed

RESULTS_DIR = Path(__file__).resolve().parents[1] / "0100_data_prep" / "results"

QUINTILES = ["1", "2"]
POPULATIONS = {
    "sex": ["female", "female", "male", "male"],
    "age_start": ["0", "5", "0", "5"],
    "age_end": ["5", "15", "5", "15"],
}
PARTIAL_MEAN = "partial_coverage_amount.mean"
PARTIAL_SD = "partial_coverage_amount.sd"


def make_table(values, **dimensions):
    """A table of these values, with its columns and rows in the order that outputs have.

    Each dimension gives its entry for each value.
    """
    names = sorted(dimensions)
    table = pd.DataFrame({**{name: dimensions[name] for name in names}, "value": values})
    return table.sort_values(names, ignore_index=True) if names else table


def make_arm_tables(*fortificants):
    """The tables that every arm gives, with a target coverage of 0.8 x 0.9 = 0.72."""
    tables = {
        "consumption.share": make_table([0.8, 0.5], wealth_quintile=QUINTILES),
        "fortifiability": make_table([0.9]),
    }
    for fortificant in fortificants:
        tables[f"{fortificant}_baseline_any_coverage"] = make_table(
            [0.4, 0.6], wealth_quintile=QUINTILES
        )
        tables[f"{fortificant}_baseline_effectiveness"] = make_table([0.5])
        tables[f"{fortificant}_intervention_coverage"] = make_table([0.8])
        tables[f"{fortificant}_intervention_effectiveness"] = make_table([0.7])
    return tables


def make_partial_tables(*fortificants):
    """The optional tables of an arm where some people are partly covered."""
    tables = {PARTIAL_MEAN: make_table([0.5]), PARTIAL_SD: make_table([0.1])}
    for fortificant in fortificants:
        tables[f"{fortificant}_baseline_full_coverage"] = make_table(
            [0.2, 0.3], wealth_quintile=QUINTILES
        )
    return tables


def calculate_coverage(tables, fortificants):
    """The table of each data need that `calculate_coverage_needs` returns, by name."""
    arm = Arm("nigeria", "wheat", tuple(fortificants), ("intervention",))
    needs = {name: DataNeed(name, arm.file, table) for name, table in tables.items()}
    result = coverage.calculate_coverage_needs(needs, arm)
    assert {need.path for need in result} == {arm.file}
    tables_by_name = {need.name: need.table for need in result}
    assert len(tables_by_name) == len(result)
    return tables_by_name


def check_table(table, expected):
    """Check the columns, their order, the order of the rows and the values."""
    pd.testing.assert_frame_equal(table.reset_index(drop=True), expected)


def read_todays_results(path):
    """A committed results file as a table, with its dimensions as strings."""
    table = pd.read_csv(RESULTS_DIR / path, dtype=str).drop(columns="vehicle_name")
    dimensions = {name: table[name] for name in table.columns if name != "value"}
    for name in {"age_start", "age_end"} & set(dimensions):
        # 5 and 5.0 are the same age
        dimensions[name] = dimensions[name].astype(float).astype(int).astype(str)
    return make_table(table["value"].astype(float), **dimensions)


def test_full_coverage_defaults_to_any_coverage():
    """With no full coverage and no partial amount, full coverage equals the fortificant's baseline coverage."""
    tables = make_arm_tables("iron", "folate")
    tables["folate_baseline_any_coverage"] = make_table([0.1])
    result = calculate_coverage(tables, ["iron", "folate"])
    check_table(
        result["iron_baseline_full_coverage"],
        make_table([0.4, 0.6], wealth_quintile=QUINTILES),
    )
    check_table(result["folate_baseline_full_coverage"], make_table([0.1]))
    # Baseline effective coverage is share x any coverage x 0.5
    check_table(
        result["iron_baseline_effective_coverage"],
        make_table([0.16, 0.15], wealth_quintile=QUINTILES),
    )


def test_partial_coverage_amount_defaults_to_zero():
    """With no full coverage and no partial amount, the mean and SD are 0."""
    result = calculate_coverage(make_arm_tables("iron"), ["iron"])
    for name in (PARTIAL_MEAN, PARTIAL_SD):
        assert len(result[name]) > 0
        assert (result[name]["value"] == 0).all()


def test_given_full_and_partial_coverage_are_used():
    """For an arm that gives both, only effective coverage is calculated, and it uses them."""
    given = make_partial_tables("iron")
    result = calculate_coverage({**make_arm_tables("iron"), **given}, ["iron"])
    assert set(result) == {
        "iron_baseline_effective_coverage",
        "iron_intervention_effective_coverage",
    }
    # Current coverage is 0.2 + 0.2 x 0.5 = 0.3 and 0.3 + 0.3 x 0.5 = 0.45
    check_table(
        result["iron_baseline_effective_coverage"],
        make_table([0.8 * 0.3 * 0.5, 0.5 * 0.45 * 0.5], wealth_quintile=QUINTILES),
    )


@pytest.mark.parametrize(
    "missing",
    [
        ["folate_baseline_full_coverage"],
        [PARTIAL_MEAN],
        [PARTIAL_SD],
        [PARTIAL_MEAN, PARTIAL_SD],
        ["iron_baseline_full_coverage", "folate_baseline_full_coverage"],
        ["folate_baseline_full_coverage", PARTIAL_MEAN, PARTIAL_SD],
    ],
    ids=", ".join,
)
def test_incomplete_partial_coverage_raises(missing):
    """Giving only some of full coverage (of each fortificant), the mean and the SD raises an error that names what is missing."""
    fortificants = ["iron", "folate"]
    tables = {**make_arm_tables(*fortificants), **make_partial_tables(*fortificants)}
    for name in missing:
        del tables[name]
    with pytest.raises(ValueError) as error:
        calculate_coverage(tables, fortificants)
    assert "nigeria/wheat.yaml" in str(error.value)
    for name in missing:
        assert name in str(error.value)


@pytest.mark.parametrize("fortificants", [["iron"], ["iron", "folate"]])
def test_every_coverage_data_need_is_calculated(fortificants):
    """The result has every coverage data need and none of the arm's own, for one and for two fortificants."""
    names = [PARTIAL_MEAN, PARTIAL_SD]
    for fortificant in fortificants:
        names += [
            f"{fortificant}_baseline_full_coverage",
            f"{fortificant}_baseline_effective_coverage",
            f"{fortificant}_intervention_effective_coverage",
        ]
    tables = make_arm_tables(*fortificants)
    result = calculate_coverage(tables, fortificants)
    assert set(result) == set(names)
    # Intervention effective coverage is share x 0.72 x 0.7
    for fortificant in fortificants:
        check_table(
            result[f"{fortificant}_intervention_effective_coverage"],
            make_table([0.4032, 0.252], wealth_quintile=QUINTILES),
        )


@pytest.mark.parametrize("fortificants", [["iron"], ["iron", "folate"]])
def test_coverage_names_are_the_calculated_data_needs(fortificants):
    """`get_coverage_names` lists each data need that is calculated for an arm that gives none, once."""
    tables = make_arm_tables(*fortificants)
    calculated = calculate_coverage(tables, fortificants)
    assert sorted(coverage.get_coverage_names(fortificants)) == sorted(calculated)


@pytest.mark.parametrize("has_partial_coverage", [False, True])
def test_calculating_coverage_does_not_change_its_input(has_partial_coverage):
    """The mapping and the tables passed in are unchanged."""
    tables = make_arm_tables("iron")
    if has_partial_coverage:
        tables.update(make_partial_tables("iron"))
    copies = {name: table.copy() for name, table in tables.items()}
    calculate_coverage(tables, ["iron"])
    assert list(tables) == list(copies)
    for name, table in tables.items():
        pd.testing.assert_frame_equal(table, copies[name])


def test_current_coverage_adds_the_partly_covered_share():
    """Current coverage is full + (any - full) x partial mean, by wealth quintile."""
    current = coverage.calculate_current_coverage(
        any_coverage=make_table([0.6, 0.8], wealth_quintile=QUINTILES),
        full_coverage=make_table([0.2, 0.4], wealth_quintile=QUINTILES),
        partial_mean=make_table([0.25, 0.5], wealth_quintile=QUINTILES),
    )
    # 0.2 + 0.4 x 0.25 and 0.4 + 0.4 x 0.5
    check_table(current, make_table([0.3, 0.6], wealth_quintile=QUINTILES))


def test_baseline_effective_coverage_matches_the_formula():
    """It is consumption share x current coverage x effectiveness, by wealth quintile."""
    result = coverage.calculate_baseline_effective_coverage(
        consumption_share=make_table([0.8, 0.5], wealth_quintile=QUINTILES),
        current_coverage=make_table([0.3, 0.6], wealth_quintile=QUINTILES),
        effectiveness=make_table([0.5, 0.9], wealth_quintile=QUINTILES),
    )
    check_table(result, make_table([0.12, 0.27], wealth_quintile=QUINTILES))


def test_intervention_effective_coverage_matches_the_formula_for_each_scenario():
    """It is consumption share x intervention coverage x fortifiability x effectiveness, for each scenario."""
    result = coverage.calculate_intervention_effective_coverage(
        consumption_share=make_table([0.8, 0.4], wealth_quintile=QUINTILES),
        current_coverage=make_table([0.3, 0.2], wealth_quintile=QUINTILES),
        intervention_coverage=make_table([0.9, 0.6], scenario=["high", "low"]),
        fortifiability=make_table([1.0, 0.5], wealth_quintile=QUINTILES),
        effectiveness=make_table([0.5, 1.0], scenario=["high", "low"]),
    )
    expected = make_table(
        [
            0.8 * 0.9 * 1.0 * 0.5,
            0.4 * 0.9 * 0.5 * 0.5,
            0.8 * 0.6 * 1.0 * 1.0,
            0.4 * 0.6 * 0.5 * 1.0,
        ],
        scenario=["high", "high", "low", "low"],
        wealth_quintile=["1", "2", "1", "2"],
    )
    check_table(result, expected)


def test_result_varies_by_every_dimension_of_its_tables():
    """Tables with different dimensions give every combination, such as sex by wealth quintile."""
    result = coverage.calculate_baseline_effective_coverage(
        consumption_share=make_table([0.8, 0.6], sex=["female", "male"]),
        current_coverage=make_table([0.5, 0.25], wealth_quintile=QUINTILES),
        effectiveness=make_table([0.5]),
    )
    expected = make_table(
        [0.2, 0.1, 0.15, 0.075],
        sex=["female", "female", "male", "male"],
        wealth_quintile=["1", "2", "1", "2"],
    )
    check_table(result, expected)


def test_result_has_no_scenario_if_no_table_has_it():
    """Intervention tables with no `scenario` column give a result with none."""
    result = coverage.calculate_intervention_effective_coverage(
        consumption_share=make_table([0.8, 0.4], wealth_quintile=QUINTILES),
        current_coverage=make_table([0.3, 0.2], wealth_quintile=QUINTILES),
        intervention_coverage=make_table([0.9]),
        fortifiability=make_table([1.0]),
        effectiveness=make_table([0.5]),
    )
    # 0.8 x 0.9 x 0.5 and 0.4 x 0.9 x 0.5
    check_table(result, make_table([0.36, 0.18], wealth_quintile=QUINTILES))


def test_consumption_share_of_one_population_applies_to_everyone():
    """A share for women aged 15 to 50 only applies to both sexes and every age group of the other tables, and its ages are not in the result."""
    share = make_table([0.8], sex=["female"], age_start=["15"], age_end=["50"])
    baseline = coverage.calculate_baseline_effective_coverage(
        consumption_share=share,
        current_coverage=make_table([0.1, 0.2, 0.3, 0.4], **POPULATIONS),
        effectiveness=make_table([0.5]),
    )
    check_table(baseline, make_table([0.04, 0.08, 0.12, 0.16], **POPULATIONS))

    intervention = coverage.calculate_intervention_effective_coverage(
        consumption_share=share,
        current_coverage=make_table([0.1, 0.2, 0.3, 0.4], **POPULATIONS),
        intervention_coverage=make_table([0.5, 0.6, 0.7, 0.8], **POPULATIONS),
        fortifiability=make_table([1.0]),
        effectiveness=make_table([0.5]),
    )
    check_table(intervention, make_table([0.2, 0.24, 0.28, 0.32], **POPULATIONS))


def test_consumption_share_of_one_population_can_vary_by_wealth_quintile():
    """A share for women aged 15 to 50 by wealth quintile applies each quintile's value to both sexes."""
    result = coverage.calculate_baseline_effective_coverage(
        consumption_share=make_table(
            [0.8, 0.5],
            sex=["female", "female"],
            age_start=["15", "15"],
            age_end=["50", "50"],
            wealth_quintile=QUINTILES,
        ),
        current_coverage=make_table([0.2, 0.4], sex=["female", "male"]),
        effectiveness=make_table([0.5]),
    )
    expected = make_table(
        [0.08, 0.05, 0.16, 0.1],
        sex=["female", "female", "male", "male"],
        wealth_quintile=[*QUINTILES, *QUINTILES],
    )
    check_table(result, expected)


def test_each_fortificant_uses_its_own_tables():
    """Iron and folate with different coverage and effectiveness give different effective coverage."""
    tables = make_arm_tables("iron", "folate")
    tables["folate_baseline_any_coverage"] = make_table([0.1])
    tables["folate_intervention_effectiveness"] = make_table([1.0])
    result = calculate_coverage(tables, ["iron", "folate"])
    expected = {
        # Share x any coverage x 0.5
        "iron_baseline_effective_coverage": [0.16, 0.15],
        "folate_baseline_effective_coverage": [0.04, 0.025],
        # Share x 0.72 x effectiveness
        "iron_intervention_effective_coverage": [0.4032, 0.252],
        "folate_intervention_effective_coverage": [0.576, 0.36],
    }
    for name, values in expected.items():
        check_table(result[name], make_table(values, wealth_quintile=QUINTILES))


def test_full_coverage_above_any_coverage_raises():
    """The error names the wealth quintile whose full coverage is too high."""
    with pytest.raises(ValueError, match="full coverage is above any coverage") as error:
        coverage.calculate_current_coverage(
            any_coverage=make_table([0.4, 0.4], wealth_quintile=QUINTILES),
            full_coverage=make_table([0.2, 0.5], wealth_quintile=QUINTILES),
            partial_mean=make_table([0.5]),
        )
    assert "'wealth_quintile': '2'" in str(error.value)
    assert "'wealth_quintile': '1'" not in str(error.value)


def test_consumption_share_of_several_populations_is_matched():
    """A share by sex and age group is matched to the same sex and age group of the other tables."""
    share = make_table([0.5, 0.6, 0.7, 0.8], **POPULATIONS)
    baseline = coverage.calculate_baseline_effective_coverage(
        consumption_share=share,
        current_coverage=make_table([0.1, 0.2, 0.3, 0.4], **POPULATIONS),
        effectiveness=make_table([1.0]),
    )
    check_table(baseline, make_table([0.05, 0.12, 0.21, 0.32], **POPULATIONS))

    intervention = coverage.calculate_intervention_effective_coverage(
        consumption_share=share,
        current_coverage=make_table([0.1, 0.2, 0.3, 0.4], **POPULATIONS),
        intervention_coverage=make_table([0.5]),
        fortifiability=make_table([1.0]),
        effectiveness=make_table([1.0]),
    )
    check_table(intervention, make_table([0.25, 0.3, 0.35, 0.4], **POPULATIONS))


def test_target_equal_to_current_coverage_uses_current_coverage():
    """A target within the tolerance of the current coverage, just below it, gives exactly the current coverage's result."""
    result = coverage.calculate_intervention_effective_coverage(
        consumption_share=make_table([1.0]),
        current_coverage=make_table([0.5, 0.5], wealth_quintile=QUINTILES),
        intervention_coverage=make_table([0.5 - 1e-9, 0.8], wealth_quintile=QUINTILES),
        fortifiability=make_table([1.0]),
        effectiveness=make_table([1.0]),
    )
    # Exact, because the difference is smaller than the tolerance of approx
    assert result["value"].tolist() == [0.5, 0.8]


def test_target_below_current_coverage_raises():
    """The error names the scenario and the wealth quintile that are too low."""
    with pytest.raises(ValueError) as error:
        coverage.calculate_intervention_effective_coverage(
            consumption_share=make_table([1.0]),
            current_coverage=make_table([0.3, 0.7], wealth_quintile=["1", "4"]),
            intervention_coverage=make_table(
                [0.9, 0.5], scenario=["full_scaleup", "partial_scaleup"]
            ),
            fortifiability=make_table([1.0]),
            effectiveness=make_table([1.0]),
        )
    message = str(error.value)
    assert "partial_scaleup" in message
    assert "full_scaleup" not in message
    # The wealth quintile 4, and not a digit of another number
    assert re.search(r"(?<![\d.])4(?!\d)", message)


@pytest.mark.parametrize(
    ("dimensions", "other_dimensions"),
    [
        (
            {"age_start": ["0", "5"], "age_end": ["5", "15"]},
            {"age_start": ["0", "5"], "age_end": ["5", "20"]},
        ),
        ({"wealth_quintile": ["1", "2"]}, {"wealth_quintile": ["1", "3"]}),
        # Entries that only one table has
        ({"wealth_quintile": ["1", "2", "3"]}, {"wealth_quintile": ["1", "2"]}),
        ({"wealth_quintile": ["1", "2"]}, {"wealth_quintile": ["1", "2", "3"]}),
        # The same entries of each dimension, in other combinations
        (
            {"sex": ["female", "male"], "wealth_quintile": ["1", "2"]},
            {"sex": ["female", "male"], "wealth_quintile": ["2", "1"]},
        ),
    ],
    ids=[
        "other ages",
        "other quintiles",
        "fewer entries",
        "more entries",
        "other combinations",
    ],
)
def test_tables_with_different_entries_raise(dimensions, other_dimensions):
    """Tables whose shared dimension has different entries, such as other age groups, raise ValueError."""

    def make_constant_table(value, dimensions):
        count = len(next(iter(dimensions.values())))
        return make_table([value] * count, **dimensions)

    with pytest.raises(ValueError):
        coverage.calculate_baseline_effective_coverage(
            consumption_share=make_table([0.8]),
            current_coverage=make_constant_table(0.2, dimensions),
            effectiveness=make_constant_table(0.5, other_dimensions),
        )
    with pytest.raises(ValueError):
        coverage.calculate_intervention_effective_coverage(
            consumption_share=make_table([0.8]),
            current_coverage=make_table([0.2]),
            intervention_coverage=make_constant_table(0.9, dimensions),
            fortifiability=make_constant_table(0.9, other_dimensions),
            effectiveness=make_table([0.5]),
        )


def test_effective_coverage_matches_todays_results():
    """For India rice, the committed inputs under `0100_data_prep/results/iron/rice` give the committed baseline and intervention effective coverage."""
    baseline_dir = "iron/rice/baseline_fortification"
    intervention_dir = "iron/rice/intervention/intervention_fortification"
    share = read_todays_results("rice/vehicle_consumption/any/india.csv")
    current = coverage.calculate_current_coverage(
        any_coverage=read_todays_results(f"{baseline_dir}/any_coverage/india.csv"),
        full_coverage=read_todays_results(f"{baseline_dir}/full_coverage/india.csv"),
        partial_mean=read_todays_results(
            f"{baseline_dir}/partial_coverage_amount/mean/india.csv"
        ),
    )
    baseline = coverage.calculate_baseline_effective_coverage(
        consumption_share=share,
        current_coverage=current,
        effectiveness=read_todays_results(f"{baseline_dir}/effectiveness/india.csv"),
    )
    intervention = coverage.calculate_intervention_effective_coverage(
        consumption_share=share,
        current_coverage=current,
        intervention_coverage=read_todays_results(
            f"{intervention_dir}/any_coverage/india.csv"
        ),
        fortifiability=read_todays_results(
            "rice/vehicle_consumption/fortifiability/india.csv"
        ),
        effectiveness=read_todays_results(f"{intervention_dir}/effectiveness/india.csv"),
    )

    dimensions = ["age_end", "age_start", "sex", "wealth_quintile"]
    for result, results_dir in ((baseline, baseline_dir), (intervention, intervention_dir)):
        expected = read_todays_results(f"{results_dir}/effective_coverage/india.csv")
        # 2 sexes x 5 age groups x 5 wealth quintiles
        assert len(result) == len(expected) == 50
        merged = result.merge(
            expected, on=dimensions, suffixes=("", "_expected"), validate="one_to_one"
        )
        assert len(merged) == 50
        assert merged["value"].tolist() == pytest.approx(merged["value_expected"].tolist())
