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
"""

import math

import pandas as pd

from lsff_utils.data_prep.strategies import ComputeStrategyError, compute_strategy

_QUINTILE = "wealth_quintile"
_TOTAL = "total"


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


def _mixture_sd(share: float, mean: float, consumer_cv: float) -> float:
    """SD of a zero-inflated normal over everyone, given the consumers' CV."""
    consumer_mean = mean / share
    return math.sqrt(
        share * (consumer_cv * consumer_mean) ** 2 + consumer_mean**2 * share * (1 - share)
    )


def _round_half_up(value: float) -> float:
    """Round half up to 2 decimal places, as the old build did."""
    return math.floor(value * 100 + 0.5) / 100
