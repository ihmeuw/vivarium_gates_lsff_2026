"""Consumption by sex, wealth quintile and age, from survey values for two groups of people.

The groups are women of reproductive age (WRA) and children under 5 (U5). The strategies in
`strategy_functions` whose names end with ``_by_age`` use these functions. Every Series
that they take is indexed by sex and wealth quintile.
"""

import itertools
import math

import numpy as np
import pandas as pd

from lsff_utils.data_prep.compute.strategies import ComputeStrategyError

_QUINTILE = "wealth_quintile"
_QUINTILE_LABELS = ("1", "2", "3", "4", "5")
_SEX = "sex"
_FEMALE = "female"
_MALE = "male"
_AGE_START = "age_start"
_AGE_END = "age_end"
_U5_MEAN_TOLERANCE = 0.1
"""The relative difference allowed between `u5_mean` and the average of the quintile means."""


def distribute_u5_mean(
    wra_mean: pd.Series, u5_mean: pd.Series, u5_quintile_probability: pd.Series
) -> pd.Series:
    """Mean of children under 5 by sex and wealth quintile, in proportion to the WRA means.

    Raise ComputeStrategyError if the parameters or the resulting means fail a check that
    `strategy_functions.estimate_consumption_mean_by_age` describes.
    """
    _check_sex_and_quintile_entries(wra_mean.index)
    _check_same_within(_QUINTILE, wra_mean, "the means of WRA")
    _check_same_within(_SEX, u5_mean, "the means of all children under 5")
    probability_sums = u5_quintile_probability.groupby(level=_SEX).sum()
    if not np.allclose(probability_sums, 1):
        raise ComputeStrategyError(
            "u5_quintile_probability must sum to 1 over the wealth quintiles of each sex, "
            f"but the sums are {probability_sums.to_dict()}."
        )
    weighted_wra_mean = _sum_by_sex(u5_quintile_probability * wra_mean)
    u5_quintile_mean = wra_mean * u5_mean / weighted_wra_mean

    averages = u5_quintile_mean.groupby(level=_SEX).mean()
    expected = u5_mean.groupby(level=_SEX).first()
    if not np.isclose(averages, expected, rtol=_U5_MEAN_TOLERANCE, atol=0).all():
        raise ComputeStrategyError(
            "the unweighted average of the wealth quintile means of children under 5 must be "
            f"within {_U5_MEAN_TOLERANCE:.0%} of u5_mean, but the averages are "
            f"{averages.to_dict()} and u5_mean is {expected.to_dict()}. The quintile means "
            "come from wra_mean and u5_quintile_probability."
        )
    return u5_quintile_mean


def distribute_u5_sd(
    wra_sd: pd.Series,
    u5_quintile_mean: pd.Series,
    u5_mean: pd.Series,
    u5_sd: pd.Series,
    u5_quintile_probability: pd.Series,
) -> pd.Series:
    """SD of children under 5 by sex and wealth quintile, in proportion to the WRA SDs.

    Raise ComputeStrategyError if `wra_sd` differs between the sexes, if `u5_sd` differs
    between the quintiles of a sex, or if the variance between the quintiles of a sex is not
    below its total variance.
    """
    _check_same_within(_QUINTILE, wra_sd, "the SDs of WRA")
    _check_same_within(_SEX, u5_sd, "the SDs of all children under 5")
    total_variance = u5_sd**2
    between_variance = _sum_by_sex(
        u5_quintile_probability * (u5_quintile_mean - u5_mean) ** 2
    )
    within_variance = total_variance - between_variance
    if not (within_variance > 0).all():
        between = between_variance.groupby(level=_SEX).first().to_dict()
        total = total_variance.groupby(level=_SEX).first().to_dict()
        raise ComputeStrategyError(
            "the variance between the wealth quintile means of children under 5 must be below "
            "their total variance, the SD of children under 5 squared, for each sex, but the "
            f"variances between quintiles are {between} and the total variances are {total}."
        )
    wra_variance = wra_sd**2
    weighted_wra_variance = _sum_by_sex(u5_quintile_probability * wra_variance)
    u5_quintile_sd: pd.Series = np.sqrt(
        wra_variance * within_variance / weighted_wra_variance
    )
    return u5_quintile_sd


def estimate_all_ages(wra: pd.Series, u5: pd.Series, statistic: str) -> pd.Series:
    """Values for all ages, from those of WRA and children under 5 by sex and wealth quintile.

    `statistic` names the values in an error message.
    """
    ratio = compute_male_to_female_ratio(u5, statistic)
    adult = wra.where(wra.index.get_level_values(_SEX) == _FEMALE, wra * ratio)
    by_age = pd.concat(
        {(0.0, 5.0): u5, (5.0, 15.0): 0.5 * adult + 0.5 * u5, (15.0, 125.0): adult},
        names=[_AGE_START, _AGE_END],
    )
    return by_age.reorder_levels([_SEX, _QUINTILE, _AGE_START, _AGE_END])


def compute_male_to_female_ratio(u5: pd.Series, statistic: str) -> float:
    """The male to female ratio of children under 5, averaged over the wealth quintiles.

    `statistic` names the values in the error message. Raise ComputeStrategyError if the ratio
    is not finite and the same in every quintile.
    """
    ratios = u5.xs(_MALE, level=_SEX) / u5.xs(_FEMALE, level=_SEX)
    ratio = float(ratios.mean())
    # np.allclose is true for ratios that are all infinite
    if not math.isfinite(ratio) or not np.allclose(ratios, ratio):
        raise ComputeStrategyError(
            f"the {_MALE} to {_FEMALE} ratio of the {statistic} of children under 5 must be "
            f"the same in every wealth quintile, but the ratios are {ratios.to_dict()}. The "
            f"{statistic} of WRA and of children under 5 must not be 0."
        )
    return ratio


def _check_sex_and_quintile_entries(index: pd.Index) -> None:
    """Raise unless the entries are both sexes by wealth quintiles 1 to 5, and no others."""
    names = list(index.names)
    if set(names) != {_SEX, _QUINTILE}:
        raise ComputeStrategyError(
            f"the parameters must vary by {_SEX} and {_QUINTILE} only, not by "
            f"{[name for name in names if name is not None]}."
        )
    entries = set(zip(index.get_level_values(_SEX), index.get_level_values(_QUINTILE)))
    expected = set(itertools.product([_FEMALE, _MALE], _QUINTILE_LABELS))
    if entries != expected:
        raise ComputeStrategyError(
            f"the parameters must have both sexes, {_FEMALE} and {_MALE}, for each wealth "
            "quintile 1 to 5. "
            f"Missing: {sorted(expected - entries)}. Not allowed: "
            f"{sorted(entries - expected, key=str)}."
        )


def _check_same_within(dimension: str, values: pd.Series, description: str) -> None:
    """Raise unless each entry of a dimension has only one value.

    `description` names the values in the error message.
    """
    if (values.groupby(level=dimension).nunique(dropna=False) != 1).any():
        raise ComputeStrategyError(
            f"{description} must be the same for every entry of one {dimension}, but they "
            f"are {values.to_dict()}."
        )


def _sum_by_sex(values: pd.Series) -> pd.Series:
    """The sum over the wealth quintiles of each sex, repeated for each quintile."""
    return values.groupby(level=_SEX).transform("sum")
