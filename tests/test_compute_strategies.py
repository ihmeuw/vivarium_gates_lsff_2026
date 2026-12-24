"""The ported compute strategies match the values the old build gave."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from lsff_utils.data_prep.strategies import ComputeStrategyError, StrategyRegistry
from tests.conftest import make_parameters

REGISTRY = StrategyRegistry()
QUINTILES = ["1", "2", "3", "4", "5"]
INDIA_HCES = Path(__file__).parent / "fixtures" / "india_hces"
HCES_DIMENSIONS = ["sex", "age_start", "age_end", "wealth_quintile"]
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
    """A table from the fixture copy of the removed `0100_data_prep/hces/` folder."""
    return pd.read_csv(INDIA_HCES / f"india_{name}.csv")


def hces_constant(value: float) -> pd.DataFrame:
    """A value repeated over the HCES entries, as the resolver broadcasts a scalar."""
    return hces("wheat_proportion_purchased").assign(value=value)


def assert_matches_india_results(
    tables: dict[str, pd.DataFrame], name: str, expected: str
) -> None:
    """The strategy's values equal a fixture copy of a result of the removed extraction notebooks."""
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
