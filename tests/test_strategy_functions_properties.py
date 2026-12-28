from __future__ import annotations

import math

import numpy as np
import pandas as pd
from hypothesis import given
from hypothesis import strategies as gen

from lsff_utils.data_prep.compute import strategy_functions

shares = gen.floats(min_value=0.01, max_value=1.0)
amounts = gen.floats(min_value=0.1, max_value=1e4)
cvs = gen.floats(min_value=0.01, max_value=5.0)
compliances = gen.floats(min_value=0.0, max_value=1.0)


@given(share=shares, mean=amounts, survey_mean=amounts, survey_sd=amounts)
def test_consumer_sd_is_assumed_cv_with_the_survey_cv(
    share: float, mean: float, survey_mean: float, survey_sd: float
) -> None:
    """consumer_sd is assumed_cv_consumer_sd with CV survey SD over survey mean."""
    assert strategy_functions.consumer_sd(
        share, mean, survey_mean, survey_sd
    ) == strategy_functions.assumed_cv_consumer_sd(share, mean, survey_sd / survey_mean)


@given(share=shares, mean=amounts, cv=cvs)
def test_assumed_cv_consumer_sd_gives_consumers_the_cv(
    share: float, mean: float, cv: float
) -> None:
    """Inverting the zero-inflated normal gives back the consumers' CV."""
    sd = strategy_functions.assumed_cv_consumer_sd(share, mean, cv)
    consumer_mean = mean / share
    consumer_variance = sd**2 / share - consumer_mean**2 * (1 - share)
    assert math.isclose(math.sqrt(consumer_variance) / consumer_mean, cv, rel_tol=1e-6)


@given(compliance=compliances)
def test_sqrt_compliance_is_within_half_a_hundredth(compliance: float) -> None:
    """The result has 2 decimal places and is within 0.005 of the square root."""
    value = strategy_functions.sqrt_compliance(compliance)
    assert math.isclose(value * 100, round(value * 100), abs_tol=1e-9)
    assert abs(value - math.sqrt(compliance)) <= 0.005 + 1e-12


@given(consolidation=compliances, compliance=compliances)
def test_gf_baseline_share_is_consolidation_times_sqrt_compliance(
    consolidation: float, compliance: float
) -> None:
    """gf_baseline_share is consolidation times sqrt_compliance."""
    assert strategy_functions.gf_baseline_share(
        consolidation, compliance
    ) == consolidation * strategy_functions.sqrt_compliance(compliance)


@given(
    means=gen.lists(amounts, min_size=5, max_size=5),
    gf_quintiles=gen.lists(amounts, min_size=5, max_size=5),
    gf_national=amounts,
)
def test_scale_to_gf_total_matches_the_gf_ratio(
    means: list[float], gf_quintiles: list[float], gf_national: float
) -> None:
    """Scaling keeps each quintile's share of the total and matches GF's ratio."""
    index = pd.Index(["1", "2", "3", "4", "5"], name="wealth_quintile")
    mean = pd.Series(means, index=index)
    scaled = strategy_functions.scale_to_gf_total(
        mean, pd.Series(gf_national, index=index), pd.Series(gf_quintiles, index=index)
    )
    ratio = gf_national / (sum(gf_quintiles) / 5)
    assert math.isclose(scaled.mean() / mean.mean(), ratio, rel_tol=1e-9)
    assert np.allclose(scaled / scaled.sum(), mean / mean.sum(), rtol=1e-9)
