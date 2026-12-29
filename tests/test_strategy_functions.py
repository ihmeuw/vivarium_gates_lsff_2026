"""The ported compute strategies match the values the old build gave."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pandas as pd
import pytest

from lsff_utils.data_prep.compute.strategies import ComputeStrategyError, StrategyRegistry
from tests.conftest import make_parameters

if TYPE_CHECKING:
    from typing import Callable

REGISTRY = StrategyRegistry()
QUINTILES = ["1", "2", "3", "4", "5"]
INDIA_HCES = Path(__file__).parent / "fixtures" / "india_hces"
HCES_DIMENSIONS = ["sex", "age_start", "age_end", "wealth_quintile"]
NIGERIA_CONSUMPTION = Path(__file__).parent / "fixtures" / "nigeria_consumption"
SEXES = ["female", "male"]
VEHICLES = ["wheat", "rice", "salt", "bouillon"]
ESTIMATE_MEAN = "estimate_consumption_mean_by_age"
ESTIMATE_SD = "estimate_consumption_sd_by_age"
ESTIMATE_CONSUMER_SD = "estimate_consumer_sd_by_age"
BY_AGE_STRATEGIES = [ESTIMATE_MEAN, ESTIMATE_SD, ESTIMATE_CONSUMER_SD]
PROPORTIONS = {
    name: "proportion"
    for name in [
        "consolidation",
        "government_share",
        "non_government_purchased",
        "share_eating",
        "compliance",
        "proportion_purchased",
        "baseline_share",
    ]
}


def by_quintile(values: list[float]) -> pd.DataFrame:
    """A parameter table by wealth quintile, from quintile 1 on."""
    return pd.DataFrame({"wealth_quintile": QUINTILES[: len(values)], "value": values})


def scalar(value: float) -> pd.DataFrame:
    """A parameter table with one value and no dimensions."""
    return pd.DataFrame({"value": [value]})


def hces(name: str) -> pd.DataFrame:
    """A table from the frozen fixture copy of the removed `0100_data_prep/hces/` folder."""
    return pd.read_csv(INDIA_HCES / f"india_{name}.csv")


def hces_constant(value: float) -> pd.DataFrame:
    """A value repeated over the HCES entries, as the resolver broadcasts a scalar."""
    return hces("wheat_proportion_purchased").assign(value=value)


def assert_matches_india_results(
    tables: dict[str, pd.DataFrame], name: str, expected: str
) -> None:
    """The strategy's values equal a fixture copy of an old `0100_data_prep/results/` file."""
    units = {parameter: PROPORTIONS[parameter] for parameter in tables}
    result = REGISTRY.get_strategy(name).call(make_parameters(tables, units))
    actual = result.set_index(HCES_DIMENSIONS)["value"].sort_index()
    wanted = pd.read_csv(INDIA_HCES / f"expected_{expected}.csv")
    wanted_values = wanted.set_index(HCES_DIMENSIONS)["value"].sort_index()
    pd.testing.assert_series_equal(actual, wanted_values, check_exact=False, rtol=1e-12)


def call(name: str, tables: dict[str, pd.DataFrame], units: dict[str, str]) -> list[float]:
    """Call a registered strategy and return its values in entry order."""
    result = REGISTRY.get_strategy(name).call(make_parameters(tables, units))
    return result["value"].tolist()


def test_strategies_are_registered() -> None:
    """Each strategy is in the registry, with its units and whole_mapping."""
    expected = {
        "consumer_sd": (
            {
                "share": "proportion",
                "mean": "g/day",
                "survey_mean": "g/day",
                "survey_sd": "g/day",
            },
            False,
        ),
        "assumed_cv_consumer_sd": (
            {"share": "proportion", "mean": "g/day", "cv": "ratio"},
            False,
        ),
        "sqrt_compliance": ({"compliance": "proportion"}, False),
        "gf_baseline_share": (
            {"consolidation": "proportion", "compliance": "proportion"},
            False,
        ),
        "scale_to_gf_total": (
            {"mean": "g/day", "gf_national": "g/day", "gf_quintiles": "g/day"},
            True,
        ),
        "government_rice_fortifiability": (
            {
                "consolidation": "proportion",
                "government_share": "proportion",
                "non_government_purchased": "proportion",
            },
            False,
        ),
        "government_rice_baseline_coverage": (
            {"share_eating": "proportion", "compliance": "proportion"},
            False,
        ),
        "purchased_fortifiability": (
            {"consolidation": "proportion", "proportion_purchased": "proportion"},
            False,
        ),
        "purchased_baseline_coverage": (
            {
                "baseline_share": "proportion",
                "consolidation": "proportion",
                "proportion_purchased": "proportion",
            },
            False,
        ),
        "purchased_gf_baseline_coverage": (
            {
                "consolidation": "proportion",
                "compliance": "proportion",
                "proportion_purchased": "proportion",
            },
            False,
        ),
        "estimate_consumption_mean_by_age": (
            {
                "wra_mean": "g/day",
                "u5_mean": "g/day",
                "u5_quintile_probability": "proportion",
            },
            True,
        ),
        "estimate_consumption_sd_by_age": (
            {
                "wra_mean": "g/day",
                "wra_sd": "g/day",
                "u5_mean": "g/day",
                "u5_sd": "g/day",
                "u5_quintile_probability": "proportion",
            },
            True,
        ),
        "estimate_consumer_sd_by_age": (
            {
                "wra_share": "proportion",
                "wra_mean": "g/day",
                "wra_survey_sd": "g/day",
                "u5_share": "proportion",
                "u5_mean": "g/day",
                "u5_survey_sd": "g/day",
                "u5_quintile_probability": "proportion",
            },
            True,
        ),
    }
    for name, (units, whole_mapping) in expected.items():
        strategy = REGISTRY.get_strategy(name)
        assert strategy.units == units
        assert strategy.whole_mapping is whole_mapping


@pytest.mark.parametrize(
    "share, mean, survey_sd, expected",
    [
        # Nigeria wheat WRA (D007)
        ([0.191, 0.253, 0.305, 0.333, 0.353],
         [16.1, 23.4, 38.2, 49.3, 62.4],
         [13.259259259259258, 18.96296296296296, 27.48148148148148, 31.33333333333333,
          32.96296296296296],
         [44.92628319827707, 55.11831630081582, 76.16641883891019, 88.41131366356372,
          101.06822713520812]),
        # Nigeria rice WRA (P008)
        ([0.336, 0.448, 0.546, 0.633, 0.676],
         [34.2, 52.4, 60.7, 73.7, 79.5],
         [24.814814814814813, 33.333333333333336, 35.03703703703703, 37.77777777777778,
          39.03703703703703],
         [64.37464734747496, 76.57236643585793, 72.88347396474586, 73.51038576210051,
          72.68774162125635]),
    ],
)  # fmt: skip
def test_consumer_sd_matches_nigeria_results(
    share: list[float], mean: list[float], survey_sd: list[float], expected: list[float]
) -> None:
    """consumer_sd gives the old build's Nigeria WRA SDs when the survey mean is the mean."""
    values = call(
        "consumer_sd",
        {
            "share": by_quintile(share),
            "mean": by_quintile(mean),
            "survey_mean": by_quintile(mean),
            "survey_sd": by_quintile(survey_sd),
        },
        {
            "share": "proportion",
            "mean": "g/day",
            "survey_mean": "g/day",
            "survey_sd": "g/day",
        },
    )
    assert values == pytest.approx(expected, rel=1e-12)


def test_consumer_sd_ticket_example() -> None:
    """Share 0.191, mean 16.1 and survey SD 13.26 give 44.93, with the share in %."""
    values = call(
        "consumer_sd",
        {
            "share": scalar(19.1),
            "mean": scalar(16.1),
            "survey_mean": scalar(16.1),
            "survey_sd": scalar(13.26),
        },
        {"share": "%", "mean": "g/day", "survey_mean": "g/day", "survey_sd": "g/day"},
    )
    assert round(values[0], 2) == 44.93


def test_consumer_sd_takes_the_cv_from_the_survey_mean() -> None:
    """The CV is survey SD over survey mean, applied to the data need's own mean."""
    same = call(
        "assumed_cv_consumer_sd",
        {"share": scalar(0.5), "mean": scalar(30.0), "cv": scalar(0.5)},
        {"share": "proportion", "mean": "g/day", "cv": "ratio"},
    )
    values = call(
        "consumer_sd",
        {
            "share": scalar(0.5),
            "mean": scalar(30.0),
            "survey_mean": scalar(20.0),
            "survey_sd": scalar(10.0),
        },
        {
            "share": "proportion",
            "mean": "g/day",
            "survey_mean": "g/day",
            "survey_sd": "g/day",
        },
    )
    assert values == pytest.approx(same, rel=1e-12)


def test_assumed_cv_consumer_sd_matches_ethiopia_results() -> None:
    """assumed_cv_consumer_sd gives the old build's Ethiopia wheat SDs with CV 0.72 (D037)."""
    values = call(
        "assumed_cv_consumer_sd",
        {
            "share": by_quintile([0.4] * 5),
            "mean": by_quintile([64.70252, 29.85205, 23.55881, 32.09161, 29.97842]),
            "cv": by_quintile([0.72] * 5),
        },
        {"share": "proportion", "mean": "g/day", "cv": "ratio"},
    )
    assert values == [
        108.1906622579034,
        49.916341114009846,
        39.393260972031946,
        53.661164029196314,
        50.127647474094914,
    ]


@pytest.mark.parametrize(
    "compliance, expected",
    [
        (0.85, 0.92),  # Nigeria wheat intervention coverage and effectiveness
        (0.63, 0.79),  # Nigeria wheat iron baseline effectiveness
        (0.05, 0.22),  # India wheat baseline effectiveness (D023)
        (0.015625, 0.13),  # √ is 0.125, which rounds half up
    ],
)
def test_sqrt_compliance(compliance: float, expected: float) -> None:
    """sqrt_compliance is √(compliance) rounded half up to 2 decimal places."""
    assert call(
        "sqrt_compliance", {"compliance": scalar(compliance)}, {"compliance": "proportion"}
    ) == [expected]


@pytest.mark.parametrize(
    "consolidation, compliance, expected",
    [
        (1.0, 0.63, 0.79),  # Nigeria wheat iron
        (0.6, 0.4, 0.6 * 0.63),  # Ethiopia wheat folate, 0.378 in the old extraction tables
        (0.035, 0.33, 0.035 * 0.57),  # India salt iron, 0.01995 in the old extraction tables
    ],
)  # fmt: skip
def test_gf_baseline_share(consolidation: float, compliance: float, expected: float) -> None:
    """gf_baseline_share rounds only the square root, not the product."""
    values = call(
        "gf_baseline_share",
        {"consolidation": scalar(consolidation), "compliance": scalar(compliance)},
        {"consolidation": "proportion", "compliance": "proportion"},
    )
    assert values == [expected]


def test_scale_to_gf_total() -> None:
    """Each quintile is scaled by GF national over the mean of the GF quintiles."""
    values = call(
        "scale_to_gf_total",
        {
            "mean": by_quintile([10.0, 20.0, 30.0, 40.0, 50.0]),
            "gf_national": by_quintile([33.0] * 5),
            "gf_quintiles": by_quintile([12.0, 24.0, 30.0, 36.0, 48.0]),
        },
        {"mean": "g/day", "gf_national": "g/day", "gf_quintiles": "g/day"},
    )
    assert values == pytest.approx([11.0, 22.0, 33.0, 44.0, 55.0])


def test_scale_to_gf_total_scales_each_sex_by_its_own_quintiles() -> None:
    """The GF quintile mean is taken over quintiles within each other dimension."""
    entries = pd.DataFrame(
        [(sex, quintile) for sex in ["female", "male"] for quintile in QUINTILES],
        columns=["sex", "wealth_quintile"],
    )
    result = REGISTRY.get_strategy("scale_to_gf_total").call(
        make_parameters(
            {
                "mean": entries.assign(value=[1.0] * 10),
                "gf_national": entries.assign(value=[2.0] * 5 + [6.0] * 5),
                "gf_quintiles": entries.assign(value=[1.0] * 5 + [2.0] * 5),
            },
            {"mean": "g/day", "gf_national": "g/day", "gf_quintiles": "g/day"},
        )
    )
    assert result.groupby("sex")["value"].agg(set).to_dict() == {
        "female": {2.0},
        "male": {3.0},
    }


def test_scale_to_gf_total_refuses_a_total_entry() -> None:
    """A `total` entry would enter the quintile mean, so it is an error."""
    quintiles = [*QUINTILES, "total"]
    table = pd.DataFrame({"wealth_quintile": quintiles, "value": [10.0] * 6})
    with pytest.raises(ComputeStrategyError, match="quintiles 1 to 5"):
        REGISTRY.get_strategy("scale_to_gf_total").call(
            make_parameters(
                {"mean": table, "gf_national": table, "gf_quintiles": table},
                {"mean": "g/day", "gf_national": "g/day", "gf_quintiles": "g/day"},
            )
        )


def test_government_rice_fortifiability_matches_india_results() -> None:
    """Government rice plus purchased non-government rice times consolidation 0.175 (P011)."""
    assert_matches_india_results(
        {
            "consolidation": hces_constant(0.175),
            "government_share": hces("proportion_government_rice"),
            "non_government_purchased": hces("non_government_rice_proportion_purchased"),
        },
        "government_rice_fortifiability",
        "rice_fortifiability",
    )


@pytest.mark.parametrize(
    "share_eating, expected",
    [
        ("share_eating_any_government_rice", "rice_any_coverage"),
        ("share_eating_only_government_rice", "rice_full_coverage"),
    ],
)
def test_government_rice_baseline_coverage_matches_india_results(
    share_eating: str, expected: str
) -> None:
    """The HCES share eating government rice times the rounded √ of compliance 0.5."""
    assert_matches_india_results(
        {"share_eating": hces(share_eating), "compliance": hces_constant(0.5)},
        "government_rice_baseline_coverage",
        expected,
    )


@pytest.mark.parametrize(
    "vehicle, consolidation", [("wheat", 0.15), ("salt", 0.331843424082351)]
)
def test_purchased_fortifiability_matches_india_results(
    vehicle: str, consolidation: float
) -> None:
    """The HCES proportion purchased times GF 2035 consolidation."""
    assert_matches_india_results(
        {
            "consolidation": hces_constant(consolidation),
            "proportion_purchased": hces(f"{vehicle}_proportion_purchased"),
        },
        "purchased_fortifiability",
        f"{vehicle}_fortifiability",
    )


@pytest.mark.parametrize(
    "vehicle, baseline_share, consolidation",
    [
        ("wheat", 0.0335, 0.15),  # D024
        ("salt", 0.035 * 0.57, 0.331843424082351),  # GF current consolidation × √ compliance
    ],
)
def test_purchased_baseline_coverage_matches_india_results(
    vehicle: str, baseline_share: float, consolidation: float
) -> None:
    """Proportion purchased times the baseline share."""
    assert_matches_india_results(
        {
            "baseline_share": hces_constant(baseline_share),
            "consolidation": hces_constant(consolidation),
            "proportion_purchased": hces(f"{vehicle}_proportion_purchased"),
        },
        "purchased_baseline_coverage",
        f"{vehicle}_any_coverage",
    )


def test_purchased_baseline_coverage_refuses_a_share_fortified_above_one() -> None:
    """A baseline share above the consolidation means more than all of it is fortified."""
    with pytest.raises(ComputeStrategyError, match="share fortified"):
        call(
            "purchased_baseline_coverage",
            {
                "baseline_share": scalar(0.5),
                "consolidation": scalar(0.25),
                "proportion_purchased": scalar(1.0),
            },
            PROPORTIONS,
        )


def test_purchased_gf_baseline_coverage_matches_india_salt_results() -> None:
    """With GF current consolidation 0.035 and compliance 0.33, the values equal the India
    salt fixture `expected_salt_any_coverage.csv` for all 50 entries."""
    proportion_purchased = hces("salt_proportion_purchased")
    assert len(proportion_purchased) == 50
    assert_matches_india_results(
        {
            "consolidation": hces_constant(0.035),
            "compliance": hces_constant(0.33),
            "proportion_purchased": proportion_purchased,
        },
        "purchased_gf_baseline_coverage",
        "salt_any_coverage",
    )


def test_purchased_gf_baseline_coverage_rounds_only_the_square_root() -> None:
    """The square root of compliance is rounded half up to 2 decimal places, and the product
    with the consolidation and the proportion purchased is not rounded."""
    values = call(
        "purchased_gf_baseline_coverage",
        {
            "consolidation": scalar(0.331),
            "compliance": scalar(0.015625),  # √ is 0.125, which rounds half up to 0.13
            "proportion_purchased": scalar(0.777),
        },
        PROPORTIONS,
    )
    assert values == pytest.approx([0.777 * 0.331 * 0.13], rel=1e-12)


def by_sex_and_quintile(values: list[float]) -> pd.DataFrame:
    """A parameter table by sex and wealth quintile. The five values of women come first."""
    entries = [(sex, quintile) for sex in SEXES for quintile in QUINTILES]
    return pd.DataFrame(entries, columns=["sex", "wealth_quintile"]).assign(value=values)


def survey_tables(vehicle: str) -> dict[str, pd.DataFrame]:
    """The table by sex and wealth quintile of each survey parameter of a vehicle.

    `survey.csv` holds the NFCMS and INTAKE values from the old literature extract, and the
    probabilities from the Nigeria DHS extract. A blank cell means that the value applies to
    every entry. The wheat tables are valid for each of the three by-age strategies.
    """
    survey = pd.read_csv(NIGERIA_CONSUMPTION / "survey.csv", dtype={"wealth_quintile": str})
    survey = survey[survey["vehicle"].isna() | (survey["vehicle"] == vehicle)]
    tables = {}
    for parameter, rows in survey.groupby("parameter"):
        values = [
            rows.loc[
                (rows["sex"].isna() | (rows["sex"] == sex))
                & (rows["wealth_quintile"].isna() | (rows["wealth_quintile"] == quintile)),
                "value",
            ].item()
            for sex in SEXES
            for quintile in QUINTILES
        ]
        tables[str(parameter)] = by_sex_and_quintile(values)
    return tables


def estimate(name: str, tables: dict[str, pd.DataFrame]) -> pd.Series:
    """Call a by-age strategy with the survey tables that it takes.

    The survey SDs of the consumer strategy are the `wra_sd` and `u5_sd` tables. The result
    is indexed by sex, age_start, age_end and wealth_quintile.
    """
    strategy = REGISTRY.get_strategy(name)
    available = {
        **tables,
        "wra_survey_sd": tables["wra_sd"],
        "u5_survey_sd": tables["u5_sd"],
    }
    taken = {parameter: available[parameter] for parameter in strategy.units}
    result = strategy.call(make_parameters(taken, strategy.units))
    dimensions = ["sex", "age_start", "age_end", "wealth_quintile"]
    return result.set_index(dimensions)["value"].sort_index()


def assert_matches_nigeria_results(name: str, vehicle: str, statistic: str) -> None:
    """The strategy's values equal the 30 rows of a vehicle's statistic in `expected.csv`.

    `expected.csv` is a frozen copy of the Nigeria amounts that the removed notebook
    `prep_extracted.ipynb` wrote to `0100_data_prep/results/`.
    """
    expected = pd.read_csv(
        NIGERIA_CONSUMPTION / "expected.csv", dtype={"wealth_quintile": str}
    )
    expected = expected[
        (expected["vehicle"] == vehicle) & (expected["statistic"] == statistic)
    ]
    dimensions = ["sex", "age_start", "age_end", "wealth_quintile"]
    wanted = expected.set_index(dimensions)["value"].to_dict()
    assert len(wanted) == 30

    actual = estimate(name, survey_tables(vehicle))
    assert len(actual) == 30
    for age in ["age_start", "age_end"]:
        assert pd.api.types.is_float_dtype(actual.index.get_level_values(age))
    assert actual.to_dict() == pytest.approx(wanted, rel=1e-12, abs=0.0)


@pytest.mark.parametrize("vehicle", VEHICLES)
def test_estimate_consumption_mean_matches_nigeria_results(vehicle: str) -> None:
    """For each vehicle, the means equal the 30 `mean` rows of
    `fixtures/nigeria_consumption/expected.csv`, from the values in its `survey.csv`.
    """
    assert_matches_nigeria_results(ESTIMATE_MEAN, vehicle, "mean")


@pytest.mark.parametrize("vehicle", ["salt", "bouillon"])
def test_estimate_consumption_sd_matches_nigeria_results(vehicle: str) -> None:
    """For salt and bouillon, the SDs equal the 30 `sd` rows of
    `fixtures/nigeria_consumption/expected.csv`, from the values in its `survey.csv`.
    """
    assert_matches_nigeria_results(ESTIMATE_SD, vehicle, "sd")


@pytest.mark.parametrize("vehicle", ["wheat", "rice"])
def test_estimate_consumer_sd_matches_nigeria_results(vehicle: str) -> None:
    """For wheat and rice, the SDs equal the 30 `sd` rows of
    `fixtures/nigeria_consumption/expected.csv`, from the values in its `survey.csv`.
    """
    assert_matches_nigeria_results(ESTIMATE_CONSUMER_SD, vehicle, "sd")


def select_sex(table: pd.DataFrame, sex: str) -> pd.Series:
    """The values of one sex, indexed by wealth quintile."""
    return table[table["sex"] == sex].set_index("wealth_quintile")["value"]


@pytest.mark.parametrize("sex", SEXES)
@pytest.mark.parametrize("vehicle", VEHICLES)
def test_estimated_u5_means_average_to_the_survey_mean(vehicle: str, sex: str) -> None:
    """The means of ages 0 to 5, weighted by the wealth quintile probabilities, equal the
    `u5_mean` of each sex.
    """
    tables = survey_tables(vehicle)
    means = estimate(ESTIMATE_MEAN, tables).loc[(sex, 0.0, 5.0)]
    probabilities = select_sex(tables["u5_quintile_probability"], sex)
    u5_mean = select_sex(tables["u5_mean"], sex)["1"]
    assert len(means) == 5
    assert (probabilities * means).sum() == pytest.approx(u5_mean, rel=1e-12)


@pytest.mark.parametrize("sex", SEXES)
@pytest.mark.parametrize("vehicle", VEHICLES)
def test_estimated_u5_sds_give_the_total_variance(vehicle: str, sex: str) -> None:
    """For ages 0 to 5 of each sex, the weighted variance between the quintile means plus the
    weighted average of the squared SDs equals `u5_sd` squared.
    """
    tables = survey_tables(vehicle)
    means = estimate(ESTIMATE_MEAN, tables).loc[(sex, 0.0, 5.0)]
    sds = estimate(ESTIMATE_SD, tables).loc[(sex, 0.0, 5.0)]
    probabilities = select_sex(tables["u5_quintile_probability"], sex)
    u5_mean = select_sex(tables["u5_mean"], sex)["1"]
    u5_sd = select_sex(tables["u5_sd"], sex)["1"]
    assert len(means) == len(sds) == 5
    between = (probabilities * (means - u5_mean) ** 2).sum()
    within = (probabilities * sds**2).sum()
    assert between + within == pytest.approx(u5_sd**2, rel=1e-12)


@pytest.mark.parametrize(
    "name, wra_parameter", [(ESTIMATE_MEAN, "wra_mean"), (ESTIMATE_SD, "wra_sd")]
)
@pytest.mark.parametrize("vehicle", VEHICLES)
def test_estimate_keeps_the_wra_values_for_adult_women(
    vehicle: str, name: str, wra_parameter: str
) -> None:
    """For women aged 15 to 125, the mean and the SD in each wealth quintile are those of
    WRA."""
    tables = survey_tables(vehicle)
    values = estimate(name, tables).loc[("female", 15.0, 125.0)]
    wanted = select_sex(tables[wra_parameter], "female")
    assert values.to_dict() == pytest.approx(wanted.to_dict(), rel=1e-12)


@pytest.mark.parametrize("sex, change", [("female", 0.01), ("male", -0.01)])
@pytest.mark.parametrize("name", BY_AGE_STRATEGIES)
def test_estimate_fails_if_probabilities_do_not_sum_to_one(
    name: str, sex: str, change: float
) -> None:
    """Each of the three by-age strategies fails if the wealth quintile
    probabilities of one sex do not sum to 1.
    """
    tables = survey_tables("wheat")
    table = tables["u5_quintile_probability"]
    table.loc[(table["sex"] == sex) & (table["wealth_quintile"] == "3"), "value"] += change
    with pytest.raises(ComputeStrategyError, match="(?i)probabilit"):
        estimate(name, tables)


@pytest.mark.parametrize(
    "dimension, entry, message",
    [("wealth_quintile", "5", "(?i)quintile"), ("sex", "male", "(?i)sex")],
)
@pytest.mark.parametrize("name", BY_AGE_STRATEGIES)
def test_estimate_fails_without_every_sex_and_wealth_quintile(
    name: str, dimension: str, entry: str, message: str
) -> None:
    """Each of the three by-age strategies fails if its parameters lack a wealth
    quintile or a sex.
    """
    tables = {
        parameter: table[table[dimension] != entry]
        for parameter, table in survey_tables("wheat").items()
    }
    # The probabilities that are left must sum to 1, or that check could fail instead.
    probability = tables["u5_quintile_probability"]
    shares = probability["value"] / probability.groupby("sex")["value"].transform("sum")
    tables["u5_quintile_probability"] = probability.assign(value=shares)
    with pytest.raises(ComputeStrategyError, match=message):
        estimate(name, tables)


@pytest.mark.parametrize("name", BY_AGE_STRATEGIES)
def test_estimate_fails_with_a_total_wealth_quintile(name: str) -> None:
    """Each of the three by-age strategies fails if its parameters have a `total`
    wealth quintile entry."""
    tables = {}
    for parameter, table in survey_tables("wheat").items():
        total = table[table["wealth_quintile"] == "1"].assign(wealth_quintile="total")
        if parameter == "u5_quintile_probability":
            # The probabilities still sum to 1, so that check cannot fail instead
            total = total.assign(value=0.0)
        tables[parameter] = pd.concat([table, total], ignore_index=True)
    with pytest.raises(ComputeStrategyError, match="total"):
        estimate(name, tables)


@pytest.mark.parametrize(
    "change_dimensions",
    [
        lambda table: table[table["sex"] == "female"].drop(columns="sex"),
        # With one age group, the probabilities of each sex still sum to 1.
        lambda table: table.assign(age_start=0.0, age_end=5.0),
    ],
    ids=["without_sex", "with_age"],
)
@pytest.mark.parametrize("name", BY_AGE_STRATEGIES)
def test_estimate_fails_for_other_dimensions(
    name: str, change_dimensions: Callable[[pd.DataFrame], pd.DataFrame]
) -> None:
    """Each of the three by-age strategies fails if its parameters do not vary by
    sex, or if they also vary by age.
    """
    tables = {
        parameter: change_dimensions(table)
        for parameter, table in survey_tables("wheat").items()
    }
    with pytest.raises(ComputeStrategyError, match="(?i)sex") as error:
        estimate(name, tables)
    # `Strategy.call` says "must return" about a bad result. The strategy must fail before.
    assert "must return" not in str(error.value)


@pytest.mark.parametrize(
    "probabilities",
    [
        # The weighted average of the WRA means is 22 and the unweighted average is 30.
        [0.4, 0.3, 0.1, 0.1, 0.1],
        # The weighted average of the WRA means is 38 and the unweighted average is 30.
        [0.1, 0.1, 0.1, 0.3, 0.4],
    ],
    ids=["above", "below"],
)
@pytest.mark.parametrize("name", BY_AGE_STRATEGIES)
def test_estimate_fails_if_quintile_means_are_far_from_the_u5_mean(
    name: str, probabilities: list[float]
) -> None:
    """Each of the three by-age strategies fails if the unweighted average of the
    quintile means of children under 5 differs from `u5_mean` by more than 10%.
    """
    # The variance between quintiles is 176, so its CV is at most √176 / 22 = 0.60. That is
    # below the CVs of children under 5 (0.76 and 0.88), so the variance check cannot fail.
    tables = {
        **survey_tables("wheat"),
        "wra_mean": by_sex_and_quintile([10.0, 20.0, 30.0, 40.0, 50.0] * 2),
        "u5_quintile_probability": by_sex_and_quintile(probabilities * 2),
    }
    with pytest.raises(ComputeStrategyError, match="(?i)average|differ|10 ?%"):
        estimate(name, tables)


def test_estimate_allows_quintile_means_within_10_percent_of_the_u5_mean() -> None:
    """The unweighted average of the quintile means of one sex can be 9% from `u5_mean`, and
    the mean strategy fails if it is 11% from it."""
    even = [0.2] * 5
    tables = {
        **survey_tables("wheat"),
        "wra_mean": by_sex_and_quintile([10.0, 20.0, 30.0, 40.0, 50.0] * 2),
    }
    # The unweighted average of the WRA means is 30. The weighted average for men is 27.6,
    # and 30 / 27.6 is 1.087.
    tables["u5_quintile_probability"] = by_sex_and_quintile(
        [*even, 0.26, 0.2, 0.2, 0.2, 0.14]
    )
    assert len(estimate(ESTIMATE_MEAN, tables)) == 30
    # The weighted average for men is 27, and 30 / 27 is 1.111
    tables["u5_quintile_probability"] = by_sex_and_quintile(
        [*even, 0.275, 0.2, 0.2, 0.2, 0.125]
    )
    with pytest.raises(ComputeStrategyError, match="average"):
        estimate(ESTIMATE_MEAN, tables)


@pytest.mark.parametrize(
    "name, parameter",
    [
        (ESTIMATE_MEAN, "wra_mean"),
        (ESTIMATE_MEAN, "u5_mean"),
        (ESTIMATE_SD, "wra_sd"),
        (ESTIMATE_SD, "u5_sd"),
        (ESTIMATE_CONSUMER_SD, "wra_share"),
        (ESTIMATE_CONSUMER_SD, "u5_share"),
    ],
)
def test_estimate_fails_if_wra_varies_by_sex_or_u5_by_quintile(
    name: str, parameter: str
) -> None:
    """The WRA values must be the same for both sexes, and the values of children under 5
    must be the same for every wealth quintile of a sex."""
    tables = survey_tables("wheat")
    table = tables[parameter]
    one_entry = (table["sex"] == "male") & (table["wealth_quintile"] == "3")
    table.loc[one_entry, "value"] *= 1.01
    with pytest.raises(ComputeStrategyError, match="must be the same for every entry"):
        estimate(name, tables)


@pytest.mark.parametrize("name", BY_AGE_STRATEGIES)
def test_estimate_fails_if_the_male_to_female_ratio_is_not_constant(name: str) -> None:
    """Each of the three by-age strategies fails if a WRA quintile mean is 0, because
    the male to female ratio of that quintile is then not defined.
    """
    # Quintile 3 has a probability of about 0.2 for both sexes, so the weighted average of
    # the WRA means is close to the unweighted average of 32.
    tables = {
        **survey_tables("wheat"),
        "wra_mean": by_sex_and_quintile([40.0, 40.0, 0.0, 40.0, 40.0] * 2),
    }
    with pytest.raises(ComputeStrategyError, match="(?i)ratio"):
        estimate(name, tables)


@pytest.mark.parametrize("sex", SEXES)
@pytest.mark.parametrize("name", [ESTIMATE_SD, ESTIMATE_CONSUMER_SD])
def test_estimate_sd_fails_if_variance_between_quintiles_is_too_large(
    name: str, sex: str
) -> None:
    """Both SD strategies fail if the variance between the quintile means of a sex is not
    below its total variance.
    """
    # With shares of 1, the SD over everyone in the consumer strategy is the survey SD.
    tables = {
        **survey_tables("wheat"),
        "wra_share": by_sex_and_quintile([1.0] * 10),
        "u5_share": by_sex_and_quintile([1.0] * 10),
    }
    # The variance between the quintile means is above 100 for both sexes.
    table = tables["u5_sd"]
    table.loc[table["sex"] == sex, "value"] = 1.0
    with pytest.raises(ComputeStrategyError, match="(?i)varianc"):
        estimate(name, tables)
