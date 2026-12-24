"""Population and pregnancy rates from GBD, for the pregnancy sim loader and the notebooks.

The values are the point estimates that the model uses for the size of the population and
for how often pregnancies end. They have no draws. Each function that has a `location`
pulls from GBD, and the `calculate_*` functions only do arithmetic.

.. warning::

   This module imports ``vivarium.inputs``, which is installed only with the ``[data]``
   extra. A simulation component must not import it.
"""

from __future__ import annotations

from collections.abc import Hashable

import numpy as np
import pandas as pd
import vivarium.gbd_mapping as gbd_mapping
import vivarium.inputs

from lsff_utils.models import data_need_loader

# https://github.com/ihmeuw/vivarium_gates_iv_iron/blob/862b057457cea2410e8d24c2c9c38c43419cd8b2/src/vivarium_gates_iv_iron/data/loader.py#L237C5-L240C6
PARTIAL_TERM_YEARS = 24 / 52
"""How long a pregnancy that ends in a miscarriage or an ectopic pregnancy lasts."""
FULL_TERM_YEARS = 40 / 52
"""How long a pregnancy that ends in a live birth or a stillbirth lasts."""

_LOCATION_AND_YEAR: list[Hashable] = ["location", "year_start", "year_end"]
_STRATA = ["sex", "age_start", "age_end", "pregnant", "wealth_quintile"]
_MAX_LEFT_OUT = 0.01


def get_total_population(location: str) -> pd.Series:
    """Return the GBD population of a location, by `sex`, `age_start` and `age_end`.

    The location can be in any case, such as `india`. The Series is named `value`.
    """
    structure = vivarium.inputs.get_population_structure(location.title())
    return structure.droplevel(_LOCATION_AND_YEAR)["value"]


def get_pregnancy_end_incidence(location: str) -> pd.Series:
    """Return the rate at which pregnancies end, by `sex`, `age_start` and `age_end`.

    It is the result of `calculate_pregnancy_end_incidence` for the GBD mean of the
    age-specific fertility rate and of the stillbirth ratio, and for the mean over the draws
    of the incidence rates of miscarriage and ectopic pregnancy.

    The location can be in any case, such as `india`. The Series is named `value`.
    """
    return calculate_pregnancy_end_incidence(*_get_pregnancy_rates(location)).rename("value")


def get_stratified_population(location: str) -> pd.DataFrame:
    """Return the population of a location by pregnancy status and wealth quintile.

    It is the result of `calculate_stratified_population` for the GBD population, the
    pregnancy prevalence and the wealth quintile probabilities that data prep writes.

    Returns
    -------
        The columns `sex`, `age_start`, `age_end`, `pregnant`, `wealth_quintile` and `value`,
        sorted by them. `pregnant` is `pregnant` or `not_pregnant`.
    """
    wealth_quintile_probabilities = pd.concat(
        [
            data_need_loader.load(f"wealth_quintile_probabilities_{status}", location).assign(
                pregnant=status
            )
            for status in ("pregnant", "not_pregnant")
        ],
        ignore_index=True,
    )
    return calculate_stratified_population(
        get_total_population(location),
        calculate_pregnancy_prevalence(*_get_pregnancy_rates(location)),
        wealth_quintile_probabilities,
    )


def calculate_pregnancy_end_incidence(
    fertility_rate: pd.Series,
    stillbirth_ratio: float,
    miscarriage_incidence: pd.Series,
    ectopic_incidence: pd.Series,
) -> pd.Series:
    """Return the rate at which pregnancies end: in a birth, a stillbirth or a loss.

    It is live births + stillbirths + miscarriages + ectopic pregnancies per person-year. The
    stillbirths are `fertility_rate` times `stillbirth_ratio`, the stillbirths per live birth.
    The three Series have the same index.
    """
    return (
        fertility_rate
        + (fertility_rate * stillbirth_ratio)
        + miscarriage_incidence
        + ectopic_incidence
    )


def calculate_pregnancy_prevalence(
    fertility_rate: pd.Series,
    stillbirth_ratio: float,
    miscarriage_incidence: pd.Series,
    ectopic_incidence: pd.Series,
) -> pd.Series:
    """Return the proportion of people who are pregnant.

    It is each rate times the length of that pregnancy: `FULL_TERM_YEARS` for live births and
    stillbirths, and `PARTIAL_TERM_YEARS` for miscarriages and ectopic pregnancies. The
    parameters are the ones of `calculate_pregnancy_end_incidence`.
    """
    return FULL_TERM_YEARS * (
        fertility_rate + fertility_rate * stillbirth_ratio
    ) + PARTIAL_TERM_YEARS * (miscarriage_incidence + ectopic_incidence)


def calculate_stratified_population(
    total_population: pd.Series,
    pregnancy_prevalence: pd.Series,
    wealth_quintile_probabilities: pd.DataFrame,
) -> pd.DataFrame:
    """Split a population by pregnancy status and wealth quintile.

    A population age group takes the probabilities of the age group that contains it. A
    group with no probabilities is left out. This happens for pregnant people outside the ages
    of the DHS survey, who are less than 1% of the population.

    Parameters
    ----------
    total_population
        The population by `sex`, `age_start` and `age_end`.
    pregnancy_prevalence
        The proportion who are pregnant, with the same index.
    wealth_quintile_probabilities
        The columns `sex`, `age_start`, `age_end`, `pregnant`, `wealth_quintile` and `value`.
        The age groups can be wider than the ones of the population.

    Returns
    -------
        The columns `sex`, `age_start`, `age_end`, `pregnant`, `wealth_quintile` and `value`,
        sorted by them.

    Raises
    ------
    ValueError
        If the probabilities of a group do not sum to 1 over the wealth quintiles, or if the
        result leaves out 1% or more of the population.
    """
    population_by_status = pd.concat(
        [
            _add_pregnancy_status(pregnancy_prevalence * total_population, "pregnant"),
            _add_pregnancy_status(
                (1 - pregnancy_prevalence) * total_population, "not_pregnant"
            ),
        ]
    ).sort_index()
    probabilities = _map_to_population_age_groups(
        wealth_quintile_probabilities, total_population
    ).set_index(_STRATA)["value"]
    sums = probabilities.groupby(population_by_status.index.names).sum()
    is_wrong = ~np.isclose(sums, 1.0)
    if is_wrong.any():
        raise ValueError(
            "the wealth quintile probabilities do not sum to 1 for: "
            f"{sums[is_wrong].to_dict()}"
        )
    stratified = population_by_status.mul(probabilities, axis=0).dropna()
    left_out = 1 - stratified.sum() / total_population.sum()
    if left_out >= _MAX_LEFT_OUT:
        raise ValueError(
            f"{left_out:.2%} of the population has no wealth quintile probabilities. It must "
            f"be less than {_MAX_LEFT_OUT:.0%}."
        )
    return (
        stratified.rename("value")
        .reset_index()[[*_STRATA, "value"]]
        .sort_values(_STRATA, ignore_index=True)
    )


def _get_pregnancy_rates(location: str) -> tuple[pd.Series, float, pd.Series, pd.Series]:
    """Return the parameters of `calculate_pregnancy_end_incidence` for a location."""
    covariates = gbd_mapping.covariates
    causes = gbd_mapping.causes
    fertility_rate = _get_covariate_mean(covariates.age_specific_fertility_rate, location)
    stillbirth_ratio = _get_covariate_mean(
        covariates.stillbirth_28_weeks_to_live_birth_ratio, location
    )
    if len(stillbirth_ratio) != 1:
        raise ValueError(
            f"GBD gives {len(stillbirth_ratio)} stillbirth ratios for {location}, not 1"
        )
    return (
        fertility_rate.droplevel(_LOCATION_AND_YEAR),
        stillbirth_ratio.iloc[0],
        _get_mean_incidence(causes.maternal_abortion_and_miscarriage, location),
        _get_mean_incidence(causes.ectopic_pregnancy, location),
    )


def _get_covariate_mean(covariate: gbd_mapping.Covariate, location: str) -> pd.Series:
    """Return the GBD mean of a covariate, without its lower and upper bounds."""
    estimate = vivarium.inputs.get_measure(covariate, "estimate", location.title())
    is_mean = estimate.index.get_level_values("parameter") == "mean_value"
    return estimate[is_mean].droplevel("parameter")["value"]


def _get_mean_incidence(cause: gbd_mapping.Cause, location: str) -> pd.Series:
    """Return the mean over the draws of the incidence rate of a cause."""
    draws = vivarium.inputs.get_measure(cause, "incidence_rate", location.title())
    return draws.droplevel(_LOCATION_AND_YEAR).mean(axis=1)


def _add_pregnancy_status(population: pd.Series, status: str) -> pd.Series:
    """Return the population with `pregnant` as the last level of its index."""
    return (
        population.rename("value")
        .to_frame()
        .assign(pregnant=status)
        .set_index("pregnant", append=True)["value"]
    )


def _map_to_population_age_groups(
    table: pd.DataFrame, total_population: pd.Series
) -> pd.DataFrame:
    """Return the table with the rows of each age group repeated for the population age
    groups that it contains."""
    age_groups = (
        total_population.reset_index()[["age_start", "age_end"]]
        .drop_duplicates()
        .sort_values("age_start")
    )
    mapped = age_groups.merge(table, how="cross", suffixes=("", "_table"))
    is_inside = (mapped.age_start >= mapped.age_start_table) & (
        mapped.age_end <= mapped.age_end_table
    )
    return mapped[is_inside].drop(columns=["age_start_table", "age_end_table"])
