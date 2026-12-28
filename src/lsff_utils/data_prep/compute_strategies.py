"""Compute strategies that turn a data need's sources into its values.

Every public function defined in this module is a compute strategy. Helper functions start
with an underscore. To add a strategy, write a function and decorate it:

    @compute_strategy(units={"compliance": "proportion"})
    def gf_target(compliance: float) -> dict[str, float]:
        \"\"\"GF compliance split equally between coverage and effectiveness.\"\"\"
        split = round(sqrt(compliance), 2)
        return {"coverage": split, "effectiveness": split}

Then name it in a data need's ``compute_strategy`` in the YAML. The parameter names are the
keys under that data need's ``parameters``.

Rules:

* Give every parameter a unit in ``units=``. Known units are listed in
  ``lsff_utils.data_prep.strategies.UNITS``. Each value in the YAML gives its own unit, and
  ``call`` converts it to the unit in ``units=`` before calling the strategy, so a strategy
  never converts units. The conversions are in ``strategies.CONVERSIONS``.
* Give it a docstring whose first line is a one-line summary, and type hints.
* Name every parameter: no ``*args`` or ``**kwargs``.
* Return a dict with every value of the data need. A data need with a single value named
  ``value`` can return a bare number instead, or a bare Series with ``whole_mapping=True``.
* Never read files. Sources do that.
* By default it is called once per wealth quintile, sex or scenario entry, with floats.
  With ``whole_mapping=True`` it is called once, with each parameter as a pandas Series
  indexed by those dimensions, and returns a dict of Series. The result has every dimension
  and entry of the parameters. It can add dimensions, such as ``age_start`` and ``age_end``.
* Return exactly what the model code needs, with all of its dimensions and entries. Only the
  parameters are broadcast: before the call, each one is repeated over the dimensions that
  it lacks and another parameter has. The result is not. It is written to the data need's
  CSV as it is, except that the rows are sorted.
"""

import math
from typing import TypeVar

import numpy as np
import pandas as pd

from lsff_utils.data_prep import consumption_by_age
from lsff_utils.data_prep.strategies import ComputeStrategyError, compute_strategy

_QUINTILE = "wealth_quintile"
_TOTAL = "total"
_ValuesT = TypeVar("_ValuesT", float, pd.Series)
"""A number for a strategy that is called per entry, or a Series for a whole mapping."""


def identity(**values: float) -> dict[str, float]:
    """Return each parameter unchanged as the data need's value of the same name."""
    return dict(values)


@compute_strategy(
    units={
        "share": "proportion",
        "mean": "g/day",
        "survey_mean": "g/day",
        "survey_sd": "g/day",
    }
)
def consumer_sd(share: float, mean: float, survey_mean: float, survey_sd: float) -> float:
    """SD over everyone when consumers have the survey's CV, survey SD over survey mean."""
    return _mixture_sd(share, mean, survey_sd / survey_mean)


@compute_strategy(units={"share": "proportion", "mean": "g/day", "cv": "ratio"})
def assumed_cv_consumer_sd(share: float, mean: float, cv: float) -> float:
    """SD over everyone when consumers have a typed CV."""
    return _mixture_sd(share, mean, cv)


@compute_strategy(units={"compliance": "proportion"})
def sqrt_compliance(compliance: float) -> float:
    """Square root of GF compliance, rounded half up to 2 decimal places."""
    return _round_half_up(math.sqrt(compliance))


@compute_strategy(units={"consolidation": "proportion", "compliance": "proportion"})
def gf_baseline_share(consolidation: float, compliance: float) -> float:
    """GF consolidation times the rounded square root of GF current compliance."""
    return consolidation * _round_half_up(math.sqrt(compliance))


@compute_strategy(
    units={"mean": "g/day", "gf_national": "g/day", "gf_quintiles": "g/day"},
    whole_mapping=True,
)
def scale_to_gf_total(
    mean: pd.Series, gf_national: pd.Series, gf_quintiles: pd.Series
) -> pd.Series:
    """Each quintile mean times GF national over the mean of the GF quintiles."""
    if _TOTAL in mean.index.get_level_values(_QUINTILE):
        raise ComputeStrategyError(
            f"scale_to_gf_total takes wealth quintiles 1 to 5 only, not '{_TOTAL}'."
        )
    others = [name for name in mean.index.names if name != _QUINTILE]
    quintile_mean = (
        gf_quintiles.groupby(level=others).transform("mean")
        if others
        else gf_quintiles.mean()
    )
    return mean * gf_national / quintile_mean


@compute_strategy(
    units={
        "consolidation": "proportion",
        "government_share": "proportion",
        "non_government_purchased": "proportion",
    }
)
def government_rice_fortifiability(
    consolidation: float, government_share: float, non_government_purchased: float
) -> float:
    """Government rice plus purchased non-government rice times industry consolidation."""
    return (
        government_share + (1 - government_share) * non_government_purchased * consolidation
    )


@compute_strategy(units={"share_eating": "proportion", "compliance": "proportion"})
def government_rice_baseline_coverage(share_eating: float, compliance: float) -> float:
    """Share eating government rice times the rounded square root of GF current compliance."""
    return share_eating * _round_half_up(math.sqrt(compliance))


@compute_strategy(units={"consolidation": "proportion", "proportion_purchased": "proportion"})
def purchased_fortifiability(consolidation: float, proportion_purchased: float) -> float:
    """Proportion purchased times industry consolidation."""
    return proportion_purchased * consolidation


@compute_strategy(
    units={
        "baseline_share": "proportion",
        "consolidation": "proportion",
        "proportion_purchased": "proportion",
    }
)
def purchased_baseline_coverage(
    baseline_share: float, consolidation: float, proportion_purchased: float
) -> float:
    """Proportion purchased times the baseline share, which must not exceed consolidation."""
    if baseline_share > consolidation:
        raise ComputeStrategyError(
            f"purchased_baseline_coverage: baseline share {baseline_share} is more than "
            f"consolidation {consolidation}, so the share fortified is above 1."
        )
    return proportion_purchased * baseline_share


@compute_strategy(
    units={
        "consolidation": "proportion",
        "compliance": "proportion",
        "proportion_purchased": "proportion",
    }
)
def purchased_gf_baseline_coverage(
    consolidation: float, compliance: float, proportion_purchased: float
) -> float:
    """Proportion purchased times the GF baseline share, as `gf_baseline_share` gives it."""
    return proportion_purchased * gf_baseline_share(consolidation, compliance)


@compute_strategy(
    units={
        "wra_mean": "g/day",
        "u5_mean": "g/day",
        "u5_quintile_probability": "proportion",
    },
    whole_mapping=True,
)
def estimate_consumption_mean_by_age(
    wra_mean: pd.Series, u5_mean: pd.Series, u5_quintile_probability: pd.Series
) -> pd.Series:
    """Mean for all ages, from women of reproductive age and children under 5.

    Every parameter is indexed by sex and wealth quintile. An input that does not vary by one
    of them has its values repeated.

    Parameters
    ----------
    wra_mean
        The mean of women of reproductive age (WRA) in each wealth quintile. The rows of both
        sexes hold the values for women.
    u5_mean
        The mean of all children under 5 of each sex. It is the same for every quintile.
    u5_quintile_probability
        The probability that a child under 5 of a sex is in a wealth quintile.

    Returns
    -------
        The mean by sex, wealth quintile, `age_start` and `age_end`:

        * Ages 0 to 5: `u5_mean`, split into wealth quintiles that have the same ratios to
          each other as the WRA means. The average of the quintile means of a sex, weighted
          by `u5_quintile_probability`, is `u5_mean`.
        * Ages 15 to 125: the WRA means for women. For men, the WRA means times the male to
          female ratio of children under 5.
        * Ages 5 to 15: halfway between the other two age groups.

    Raises
    ------
    ComputeStrategyError
        If the parameters are not indexed by sex and wealth quintile only, with both sexes
        and quintiles 1 to 5.
        If `wra_mean` differs between the sexes, or `u5_mean` between the quintiles of a sex.
        If the probabilities of a sex do not sum to 1.
        If the unweighted average of the quintile means of children under 5 differs from
        `u5_mean` by more than 10%.
        If the male to female ratio is not the same in every quintile.
    """
    u5_quintile_mean = consumption_by_age.distribute_u5_mean(
        wra_mean, u5_mean, u5_quintile_probability
    )
    return consumption_by_age.estimate_all_ages(wra_mean, u5_quintile_mean, "means")


@compute_strategy(
    units={
        "wra_mean": "g/day",
        "wra_sd": "g/day",
        "u5_mean": "g/day",
        "u5_sd": "g/day",
        "u5_quintile_probability": "proportion",
    },
    whole_mapping=True,
)
def estimate_consumption_sd_by_age(
    wra_mean: pd.Series,
    wra_sd: pd.Series,
    u5_mean: pd.Series,
    u5_sd: pd.Series,
    u5_quintile_probability: pd.Series,
) -> pd.Series:
    """SD for all ages, from women of reproductive age and children under 5.

    The variance of the children of a sex is the variance between the means of the wealth
    quintiles plus the average variance within them. The WRA variances times one factor for
    each sex give the variances within the quintiles.

    Every parameter is indexed as in `estimate_consumption_mean_by_age`.

    Parameters
    ----------
    wra_mean
        The mean of women of reproductive age (WRA) in each wealth quintile.
    wra_sd
        The SD of WRA in each wealth quintile.
    u5_mean
        The mean of all children under 5 of each sex.
    u5_sd
        The SD of all children under 5 of each sex.
    u5_quintile_probability
        The probability that a child under 5 of a sex is in a wealth quintile.

    Returns
    -------
        The SD by sex, wealth quintile, `age_start` and `age_end`. The ages from 5 follow from
        the SDs of children under 5 and of WRA as they do for the mean.

    Raises
    ------
    ComputeStrategyError
        If the means, the SDs or the probabilities have a problem that
        `estimate_consumption_mean_by_age` describes.
        If the variance between the quintiles of a sex is not below its total variance.
    """
    u5_quintile_mean = consumption_by_age.distribute_u5_mean(
        wra_mean, u5_mean, u5_quintile_probability
    )
    # The SDs do not use the ratio of the means, but must fail for the same means
    consumption_by_age.compute_male_to_female_ratio(u5_quintile_mean, "means")
    u5_quintile_sd = consumption_by_age.distribute_u5_sd(
        wra_sd, u5_quintile_mean, u5_mean, u5_sd, u5_quintile_probability
    )
    return consumption_by_age.estimate_all_ages(wra_sd, u5_quintile_sd, "SDs")


@compute_strategy(
    units={
        "wra_share": "proportion",
        "wra_mean": "g/day",
        "wra_survey_sd": "g/day",
        "u5_share": "proportion",
        "u5_mean": "g/day",
        "u5_survey_sd": "g/day",
        "u5_quintile_probability": "proportion",
    },
    whole_mapping=True,
)
def estimate_consumer_sd_by_age(
    wra_share: pd.Series,
    wra_mean: pd.Series,
    wra_survey_sd: pd.Series,
    u5_share: pd.Series,
    u5_mean: pd.Series,
    u5_survey_sd: pd.Series,
    u5_quintile_probability: pd.Series,
) -> pd.Series:
    """SD for all ages when consumers have the survey's CV, survey SD over survey mean.

    `consumer_sd` gives the SD over everyone from the share who consume, the mean, and the
    survey's mean and SD. This strategy does the same for women of reproductive age (WRA)
    and for children under 5, with their means as the survey means. It then gives the SDs
    of all ages as `estimate_consumption_sd_by_age` does.

    Every parameter is indexed as in `estimate_consumption_mean_by_age`.

    Parameters
    ----------
    wra_share
        The share of WRA who consume, in each wealth quintile.
    wra_mean
        The mean of WRA in each wealth quintile, over everyone.
    wra_survey_sd
        The survey's SD of WRA in each wealth quintile.
    u5_share
        The share of all children under 5 of each sex who consume.
    u5_mean
        The mean of all children under 5 of each sex, over everyone.
    u5_survey_sd
        The survey's SD of all children under 5 of each sex.
    u5_quintile_probability
        The probability that a child under 5 of a sex is in a wealth quintile.

    Returns
    -------
        The SD over everyone by sex, wealth quintile, `age_start` and `age_end`.

    Raises
    ------
    ComputeStrategyError
        For the problems that `estimate_consumption_sd_by_age` describes. An error
        about SDs is about these SDs over everyone, not the survey SDs.
    """
    return estimate_consumption_sd_by_age(
        wra_mean=wra_mean,
        wra_sd=_mixture_sd(wra_share, wra_mean, wra_survey_sd / wra_mean),
        u5_mean=u5_mean,
        u5_sd=_mixture_sd(u5_share, u5_mean, u5_survey_sd / u5_mean),
        u5_quintile_probability=u5_quintile_probability,
    )


def _mixture_sd(share: _ValuesT, mean: _ValuesT, consumer_cv: _ValuesT) -> _ValuesT:
    """SD of a zero-inflated normal over everyone, given the consumers' CV."""
    consumer_mean = mean / share
    sd: _ValuesT = np.sqrt(
        share * (consumer_cv * consumer_mean) ** 2 + consumer_mean**2 * share * (1 - share)
    )
    return sd


def _round_half_up(value: float) -> float:
    """Round half up to 2 decimal places, as the old build did."""
    return math.floor(value * 100 + 0.5) / 100
