"""Tests of the population and pregnancy calculations. No test pulls from GBD."""

from pathlib import Path

import pandas as pd
import pytest

# `population` needs the `[data]` extra
inputs = pytest.importorskip("vivarium.inputs")

import vivarium.gbd_mapping as gbd_mapping  # noqa: E402

from lsff_utils import snakemake_utils  # noqa: E402
from lsff_utils.models import data_need_loader, population  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]

GROUP_COLUMNS = ["sex", "age_start", "age_end"]
STRATIFIED_COLUMNS = [*GROUP_COLUMNS, "pregnant", "wealth_quintile", "value"]
WOMEN_20_TO_25 = ("Female", 20.0, 25.0)
WOMEN_25_TO_30 = ("Female", 25.0, 30.0)
MEN_20_TO_25 = ("Male", 20.0, 25.0)


def _make_series(values_by_group):
    """A Series named `value`, by sex and age, from `{(sex, age_start, age_end): value}`."""
    index = pd.MultiIndex.from_tuples(list(values_by_group), names=GROUP_COLUMNS)
    return pd.Series(list(values_by_group.values()), index=index, name="value", dtype=float)


def _make_probabilities(*groups):
    """A table of wealth quintile probabilities.

    Each group is its sex, age_start, age_end and pregnancy status, and then a list with the
    probability of each of the five quintiles.
    """
    rows = [
        (*group, quintile, value)
        for *group, values in groups
        for quintile, value in enumerate(values, 1)
    ]
    return pd.DataFrame(rows, columns=STRATIFIED_COLUMNS)


def _make_gbd_frame(rows, levels, columns):
    """A table like the ones of `vivarium.inputs`, for India in 2023.

    Each row has the values of the levels, and then the values of the columns.
    """
    table = pd.DataFrame(rows, columns=[*levels, *columns])
    table = table.assign(location="India", year_start=2023, year_end=2024)
    return table.set_index(["location", *levels, "year_start", "year_end"])


@pytest.fixture
def use_gbd(monkeypatch):
    """A function that makes `vivarium.inputs` give fixed tables.

    It takes the population table, and the measure tables by entity name and measure. It
    returns the list of the locations that are then asked for.
    """

    def use(population_table=None, measure_tables=None):
        locations = []

        def get_population_structure(location, *args, **kwargs):
            locations.append(location)
            return population_table.copy()

        def get_measure(entity, measure, location, *args, **kwargs):
            locations.append(location)
            return measure_tables[entity.name, measure].copy()

        monkeypatch.setattr(inputs, "get_population_structure", get_population_structure)
        monkeypatch.setattr(inputs, "get_measure", get_measure)
        return locations

    return use


def _make_measure_tables(fertility_rate, stillbirth_ratio, miscarriage, ectopic):
    """The four measure tables that the pregnancy functions pull, by entity name and measure.

    `fertility_rate` has the mean of each group, and `miscarriage` and `ectopic` have a list
    of draws for each group. The lower and upper values are far from the means, so a
    function that uses them gives a wrong result.
    """
    fertility_rows = []
    for group, mean in fertility_rate.items():
        fertility_rows += [
            (*group, "mean_value", mean),
            (*group, "lower_value", 7.0),
            (*group, "upper_value", 9.0),
        ]
    ratio_rows = [
        ("mean_value", stillbirth_ratio),
        ("lower_value", 7.0),
        ("upper_value", 9.0),
    ]
    covariates, causes = gbd_mapping.covariates, gbd_mapping.causes
    tables = {
        (covariates.age_specific_fertility_rate.name, "estimate"): _make_gbd_frame(
            fertility_rows, [*GROUP_COLUMNS, "parameter"], ["value"]
        ),
        (
            covariates.stillbirth_28_weeks_to_live_birth_ratio.name,
            "estimate",
        ): _make_gbd_frame(ratio_rows, ["parameter"], ["value"]),
    }
    for cause, draws_by_group in (
        (causes.maternal_abortion_and_miscarriage, miscarriage),
        (causes.ectopic_pregnancy, ectopic),
    ):
        tables[cause.name, "incidence_rate"] = _make_gbd_frame(
            [(*group, *draws) for group, draws in draws_by_group.items()],
            GROUP_COLUMNS,
            ["draw_0", "draw_1"],
        )
    return tables


def test_pregnancy_end_incidence_sums_every_way_a_pregnancy_ends():
    """On a fixed input, it is births + births x stillbirth ratio + miscarriages + ectopic
    pregnancies."""
    incidence = population.calculate_pregnancy_end_incidence(
        fertility_rate=_make_series({WOMEN_20_TO_25: 0.1, WOMEN_25_TO_30: 0.2}),
        stillbirth_ratio=0.05,
        miscarriage_incidence=_make_series({WOMEN_20_TO_25: 0.01, WOMEN_25_TO_30: 0.04}),
        ectopic_incidence=_make_series({WOMEN_20_TO_25: 0.002, WOMEN_25_TO_30: 0.006}),
    )
    # 0.1 + 0.005 + 0.01 + 0.002, and 0.2 + 0.01 + 0.04 + 0.006
    assert incidence.to_dict() == pytest.approx(
        {WOMEN_20_TO_25: 0.117, WOMEN_25_TO_30: 0.256}
    )


def test_pregnancy_prevalence_weights_each_rate_by_its_length():
    """On a fixed input, births and stillbirths count 40/52 and miscarriages and ectopic
    pregnancies count 24/52."""
    prevalence = population.calculate_pregnancy_prevalence(
        fertility_rate=_make_series({WOMEN_20_TO_25: 0.52, WOMEN_25_TO_30: 0.26}),
        stillbirth_ratio=0.25,
        miscarriage_incidence=_make_series({WOMEN_20_TO_25: 0.1, WOMEN_25_TO_30: 0.052}),
        ectopic_incidence=_make_series({WOMEN_20_TO_25: 0.03, WOMEN_25_TO_30: 0.026}),
    )
    # 0.65 x 40/52 is 0.5 and 0.13 x 24/52 is 0.06. 0.325 x 40/52 is 0.25 and 0.078 x 24/52
    # is 0.036.
    assert prevalence.to_dict() == pytest.approx(
        {WOMEN_20_TO_25: 0.56, WOMEN_25_TO_30: 0.286}
    )


def test_stratified_population_splits_by_pregnancy_and_quintile():
    """On a fixed input, each value is population x (prevalence or 1 - prevalence) x
    quintile probability, and the columns and order are the documented ones."""
    stratified = population.calculate_stratified_population(
        # The groups are not in order, so the function must sort them
        total_population=_make_series({MEN_20_TO_25: 500, WOMEN_20_TO_25: 1000}),
        pregnancy_prevalence=_make_series({MEN_20_TO_25: 0, WOMEN_20_TO_25: 0.1}),
        wealth_quintile_probabilities=_make_probabilities(
            (*WOMEN_20_TO_25, "pregnant", [0.4, 0.3, 0.1, 0.1, 0.1]),
            (*MEN_20_TO_25, "not_pregnant", [0.2, 0.2, 0.2, 0.2, 0.2]),
            (*WOMEN_20_TO_25, "not_pregnant", [0.1, 0.2, 0.2, 0.2, 0.3]),
        ),
    )
    # 900 women are not pregnant and 100 are
    expected = _make_probabilities(
        (*WOMEN_20_TO_25, "not_pregnant", [90.0, 180.0, 180.0, 180.0, 270.0]),
        (*WOMEN_20_TO_25, "pregnant", [40.0, 30.0, 10.0, 10.0, 10.0]),
        (*MEN_20_TO_25, "not_pregnant", [100.0, 100.0, 100.0, 100.0, 100.0]),
    )
    assert list(stratified.columns) == STRATIFIED_COLUMNS
    pd.testing.assert_frame_equal(
        stratified.reset_index(drop=True), expected, check_dtype=False
    )


def test_stratified_population_sums_to_the_total():
    """When every group has probabilities, the result sums to the total population."""
    stratified = population.calculate_stratified_population(
        total_population=_make_series(
            {WOMEN_20_TO_25: 1234, WOMEN_25_TO_30: 987, MEN_20_TO_25: 1111}
        ),
        pregnancy_prevalence=_make_series(
            {WOMEN_20_TO_25: 0.12, WOMEN_25_TO_30: 0.2, MEN_20_TO_25: 0}
        ),
        wealth_quintile_probabilities=_make_probabilities(
            ("Female", 15.0, 30.0, "pregnant", [0.3, 0.25, 0.2, 0.15, 0.1]),
            ("Female", 15.0, 30.0, "not_pregnant", [0.15, 0.2, 0.2, 0.2, 0.25]),
            ("Male", 15.0, 30.0, "not_pregnant", [0.1, 0.2, 0.3, 0.2, 0.2]),
        ),
    )
    assert stratified["value"].sum() == pytest.approx(3332)


def test_stratified_population_maps_wider_age_groups():
    """A population age group takes the probabilities of the wider group that contains it."""
    groups = [("Female", 15.0, 20.0), WOMEN_20_TO_25, WOMEN_25_TO_30]
    stratified = population.calculate_stratified_population(
        total_population=_make_series(dict(zip(groups, [1000, 2000, 3000]))),
        pregnancy_prevalence=_make_series(dict.fromkeys(groups, 0)),
        wealth_quintile_probabilities=_make_probabilities(
            ("Female", 15.0, 25.0, "not_pregnant", [0.6, 0.1, 0.1, 0.1, 0.1]),
            ("Female", 25.0, 50.0, "not_pregnant", [0.1, 0.1, 0.1, 0.1, 0.6]),
        ),
    )
    not_pregnant = stratified[stratified["pregnant"] == "not_pregnant"]
    assert len(not_pregnant) == 15
    poorest = not_pregnant[not_pregnant["wealth_quintile"] == 1]
    assert poorest.set_index(GROUP_COLUMNS)["value"].to_dict() == pytest.approx(
        {("Female", 15.0, 20.0): 600, WOMEN_20_TO_25: 1200, WOMEN_25_TO_30: 300}
    )


def test_stratified_population_leaves_out_a_small_group_with_no_probabilities():
    """Pregnant people at an age with no pregnant probabilities, less than 1% of the total,
    have no rows."""
    girls = ("Female", 10.0, 15.0)
    even = [0.2, 0.2, 0.2, 0.2, 0.2]
    stratified = population.calculate_stratified_population(
        total_population=_make_series({girls: 10_000, WOMEN_20_TO_25: 10_000}),
        # 10 girls are pregnant, of 20,000 people
        pregnancy_prevalence=_make_series({girls: 0.001, WOMEN_20_TO_25: 0.1}),
        wealth_quintile_probabilities=_make_probabilities(
            (*girls, "not_pregnant", even),
            (*WOMEN_20_TO_25, "not_pregnant", even),
            (*WOMEN_20_TO_25, "pregnant", even),
        ),
    )
    totals = stratified.groupby(["age_start", "pregnant"])["value"].sum()
    assert totals.to_dict() == pytest.approx(
        {(10.0, "not_pregnant"): 9990, (20.0, "not_pregnant"): 9000, (20.0, "pregnant"): 1000}
    )
    assert stratified["value"].notna().all()


def test_stratified_population_fails_when_1_percent_or_more_is_left_out():
    """It raises `ValueError`."""
    with pytest.raises(ValueError):
        population.calculate_stratified_population(
            total_population=_make_series({WOMEN_20_TO_25: 1000}),
            # 2% of the people are pregnant, and they have no probabilities
            pregnancy_prevalence=_make_series({WOMEN_20_TO_25: 0.02}),
            wealth_quintile_probabilities=_make_probabilities(
                (*WOMEN_20_TO_25, "not_pregnant", [0.2, 0.2, 0.2, 0.2, 0.2])
            ),
        )


def test_stratified_population_fails_when_probabilities_do_not_sum_to_1():
    """It raises `ValueError`."""
    with pytest.raises(ValueError):
        population.calculate_stratified_population(
            total_population=_make_series({WOMEN_20_TO_25: 1000}),
            pregnancy_prevalence=_make_series({WOMEN_20_TO_25: 0.1}),
            wealth_quintile_probabilities=_make_probabilities(
                (*WOMEN_20_TO_25, "not_pregnant", [0.2, 0.2, 0.2, 0.2, 0.2]),
                # These sum to 1.1, so no part of the population is left out
                (*WOMEN_20_TO_25, "pregnant", [0.3, 0.2, 0.2, 0.2, 0.2]),
            ),
        )


def test_get_total_population_drops_the_location_and_year(use_gbd):
    """With the GBD call mocked, the index is sex, age_start and age_end, the name is `value`,
    and the call gets the location in title case."""
    locations = use_gbd(
        population_table=_make_gbd_frame(
            [(*WOMEN_20_TO_25, 1000.0), (*MEN_20_TO_25, 500.0)], GROUP_COLUMNS, ["value"]
        )
    )
    total = population.get_total_population("india")
    assert locations == ["India"]
    assert isinstance(total, pd.Series)
    assert total.name == "value"
    assert list(total.index.names) == GROUP_COLUMNS
    assert total.to_dict() == {WOMEN_20_TO_25: 1000.0, MEN_20_TO_25: 500.0}


def test_get_pregnancy_end_incidence_uses_gbd_means(use_gbd):
    """With the GBD calls mocked, only the `mean_value` rows of the fertility rate and the
    stillbirth ratio count, and the `incidence_rate` draws of the two causes are averaged."""
    locations = use_gbd(
        measure_tables=_make_measure_tables(
            fertility_rate={WOMEN_20_TO_25: 0.1, WOMEN_25_TO_30: 0.2},
            stillbirth_ratio=0.05,
            miscarriage={WOMEN_20_TO_25: [0.01, 0.03], WOMEN_25_TO_30: [0.02, 0.06]},
            ectopic={WOMEN_20_TO_25: [0.001, 0.003], WOMEN_25_TO_30: [0.004, 0.008]},
        )
    )
    incidence = population.get_pregnancy_end_incidence("india")
    assert set(locations) == {"India"}
    assert incidence.name == "value"
    assert list(incidence.index.names) == GROUP_COLUMNS
    # 0.1 + 0.005 + 0.02 + 0.002, and 0.2 + 0.01 + 0.04 + 0.006
    assert incidence.to_dict() == pytest.approx(
        {WOMEN_20_TO_25: 0.127, WOMEN_25_TO_30: 0.256}
    )


def test_get_stratified_population_combines_gbd_and_data_prep(use_gbd, monkeypatch):
    """With the GBD calls and the data prep reader mocked, the result equals
    `calculate_stratified_population` for those inputs, with both pregnancy groups. The CSVs
    that it loads are the ones that `get_stratified_population_inputs` gives to Snakemake."""
    use_gbd(
        population_table=_make_gbd_frame(
            [(*WOMEN_20_TO_25, 1000.0), (*MEN_20_TO_25, 500.0)], GROUP_COLUMNS, ["value"]
        ),
        # As in the test of the prevalence, 0.56 of the women are pregnant
        measure_tables=_make_measure_tables(
            fertility_rate={WOMEN_20_TO_25: 0.52, MEN_20_TO_25: 0.0},
            stillbirth_ratio=0.25,
            miscarriage={WOMEN_20_TO_25: [0.05, 0.15], MEN_20_TO_25: [0.0, 0.0]},
            ectopic={WOMEN_20_TO_25: [0.02, 0.04], MEN_20_TO_25: [0.0, 0.0]},
        ),
    )
    probabilities = _make_probabilities(
        ("Female", 15.0, 30.0, "pregnant", [0.4, 0.3, 0.1, 0.1, 0.1]),
        ("Female", 15.0, 30.0, "not_pregnant", [0.1, 0.2, 0.2, 0.2, 0.3]),
        ("Male", 15.0, 30.0, "not_pregnant", [0.2, 0.2, 0.2, 0.2, 0.2]),
    )

    loaded_files = []

    def load(name, location=None, vehicle=None):
        loaded_files.append(data_need_loader.get_file(name, location, vehicle))
        assert location.lower() == "india"
        assert vehicle is None
        pregnant = name.removeprefix("wealth_quintile_probabilities_")
        assert pregnant in ("pregnant", "not_pregnant"), name
        # A CSV has no column for the pregnancy status
        rows = probabilities[probabilities["pregnant"] == pregnant]
        return rows.drop(columns="pregnant").reset_index(drop=True)

    monkeypatch.setattr(data_need_loader, "load", load)
    stratified = population.get_stratified_population("india")

    module_file, *csvs = snakemake_utils.get_stratified_population_inputs("india")
    assert (REPO_ROOT / module_file).is_file()
    assert sorted(csvs) == sorted(loaded_files)

    expected = population.calculate_stratified_population(
        _make_series({WOMEN_20_TO_25: 1000, MEN_20_TO_25: 500}),
        _make_series({WOMEN_20_TO_25: 0.56, MEN_20_TO_25: 0}),
        probabilities,
    )
    pd.testing.assert_frame_equal(
        stratified.reset_index(drop=True), expected.reset_index(drop=True), check_dtype=False
    )
    women = stratified[stratified["sex"] == "Female"]
    assert women.groupby("pregnant")["value"].sum().to_dict() == pytest.approx(
        {"not_pregnant": 440, "pregnant": 560}
    )
