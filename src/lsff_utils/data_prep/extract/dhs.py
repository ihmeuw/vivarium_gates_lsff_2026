"""Compute the DHS tables of a location from its survey files."""

import pathlib
from collections.abc import Mapping

import numpy as np
import pandas as pd

from lsff_utils import data_processing
from lsff_utils.data_prep.extract.utilities import to_long, weighted_avg_and_std

ID_COLUMNS = ["cluster_number", "household_number", "line_number"]
"""The columns that identify a person in both the women's and household member files."""

AGE_BIN_EDGES = [0, 5, 15, 30, 50, 125]
"""The edges of the age groups the tables are stratified by."""

STRATA = ["sex", "age_start", "age_end", "pregnant"]
"""The groups the wealth quintile probabilities are computed within."""

NOT_MEASURED = {
    "not tested": np.nan,
    "not present": np.nan,
    "refused": np.nan,
    "other": np.nan,
}
"""Hemoglobin answers that mean there is no measurement."""

MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}
"""Month names to month numbers."""


def extract_tables(settings: Mapping) -> pd.DataFrame:
    """The DHS extract rows of one location's survey files, with no location."""
    directory = pathlib.Path(settings["directory"])
    women = _read_women(directory / settings["women"])
    births = _read_births(directory / settings["births"])
    members = _read_household_members(directory / settings["household_members"], women)
    hemoglobin = _hemoglobin_disparities(women, members)
    tables = [
        to_long(hemoglobin["mean"], "hemoglobin_mean_disparities"),
        to_long(hemoglobin["sd"], "hemoglobin_sd_disparities"),
        to_long(_wealth_quintile_probabilities(members), "wealth_quintile_probabilities"),
        to_long(_birth_weight_disparities(births), "birth_weight_disparities"),
    ]
    method = settings.get("maternal_mortality")
    if method == "household_deaths":
        rates = _household_death_maternal_mortality_rates(
            directory / settings["households"], members
        )
    elif method == "siblings":
        rates = _sibling_maternal_mortality_rates(directory / settings["women"])
    elif method is not None:
        raise ValueError(f"Unknown maternal_mortality method: {method}")
    if method is not None:
        disparities = _maternal_disorders_incidence_disparities(rates, births, women)
        tables.append(to_long(disparities, "maternal_disorders_incidence_disparities"))
    return pd.concat(tables, ignore_index=True)


def _read(path: pathlib.Path, columns: Mapping[str, str]) -> pd.DataFrame:
    """Read and rename columns of a DHS file, recode its wealth quintile and scale its weight."""
    df = pd.read_stata(path, columns=list(columns))[list(columns)].rename(columns=columns)
    df["wealth_quintile"] = data_processing.recode_dhs_wealth_quintile(df.wealth_quintile)
    df["weight"] = df.weight / 1_000_000
    return df


def _read_women(path: pathlib.Path) -> pd.DataFrame:
    """One row per woman of reproductive age, with her pregnancy status."""
    women = _read(
        path,
        {
            "v001": "cluster_number",
            "v002": "household_number",
            "v003": "line_number",
            "v005": "weight",
            "v008": "interview_date",
            "v011": "date_of_birth",
            "v190": "wealth_quintile",
            "v213": "currently_pregnant",
        },
    )
    women["pregnant"] = women.currently_pregnant.str.strip().map(
        {
            "not pregnant, don't know": "not_pregnant",
            "no or unsure": "not_pregnant",
            "pregnant": "pregnant",
            "yes": "pregnant",
        }
    )
    return women


def _read_births(path: pathlib.Path) -> pd.DataFrame:
    """One row per birth, with its birth weight."""
    births = _read(
        path,
        {
            "v005": "weight",
            "v008": "interview_date",
            "v190": "wealth_quintile",
            "b3": "birth_date",
            "m19": "birth_weight_kilograms",
        },
    )
    births["birth_weight_kilograms"] = (
        births.birth_weight_kilograms.astype(object)
        .replace({"not weighed at birth": np.nan, "don't know": np.nan})
        .astype(float)
    )
    return births


def _read_household_members(path: pathlib.Path, women: pd.DataFrame) -> pd.DataFrame:
    """One row per household member, with age group, pregnancy status and hemoglobin."""
    members = _read(
        path,
        {
            "hv001": "cluster_number",
            "hv002": "household_number",
            "hv005": "weight",
            "hv008": "date_of_interview",
            "hvidx": "line_number",
            "hv105": "age",
            "hv104": "sex",
            "hv270": "wealth_quintile",
            "ha56": "hemoglobin_adjusted_adult",
            "ha57": "anemia_adult",
            "hc56": "hemoglobin_adjusted_child",
            "hc57": "anemia_child",
        },
    )
    members = members.merge(women[ID_COLUMNS + ["pregnant"]], on=ID_COLUMNS, how="left")
    members["pregnant"] = members.pregnant.fillna("not_pregnant")
    members["age"] = (
        members.age.astype(object).replace({"95+": 95, "don't know": np.nan}).astype(float)
    )
    members["sex"] = members.sex.str.title()
    age_group = pd.IntervalIndex(
        pd.cut(members.age, AGE_BIN_EDGES, right=False, include_lowest=True)
    )
    members["age_start"] = age_group.left
    members["age_end"] = age_group.right
    for column in ["hemoglobin_adjusted_child", "hemoglobin_adjusted_adult"]:
        members[column] = members[column].astype(str).replace(NOT_MEASURED).astype(float)
    for column in ["hemoglobin_adjusted", "anemia"]:
        if not (members.filter(like=column).notnull().sum(axis=1) <= 1).all():
            raise ValueError(
                f"Some DHS household members have both a child and an adult {column} value."
            )
    members["hemoglobin_adjusted"] = members.hemoglobin_adjusted_child.fillna(
        members.hemoglobin_adjusted_adult
    )
    members["anemia"] = members.anemia_child.astype(object).fillna(
        members.anemia_adult.astype(object)
    )
    return members


def _hemoglobin_disparities(women: pd.DataFrame, members: pd.DataFrame) -> pd.DataFrame:
    """Hemoglobin mean and SD by sex, age group, pregnancy status and wealth quintile."""
    joined = women.merge(
        members.drop(columns=["weight"]), on=ID_COLUMNS, suffixes=("_wra", "_hhm"), how="left"
    )
    if len(joined) != len(women):
        raise ValueError("Some DHS women match more than one household member.")
    for column in (set(women.columns) & set(members.columns)) - set(ID_COLUMNS) - {"weight"}:
        if not (joined[f"{column}_wra"] == joined[f"{column}_hhm"]).all():
            raise ValueError(
                f"The DHS women's and household member files disagree on {column}."
            )
        joined[column] = joined[f"{column}_wra"]
        joined = joined.drop(columns=[f"{column}_wra", f"{column}_hhm"])

    tested = joined[(joined.pregnant == "pregnant") & joined.anemia.notnull()]
    if not tested.hemoglobin_adjusted.notnull().all():
        raise ValueError("Some pregnant DHS women with an anemia status have no hemoglobin.")
    if not ((tested.anemia == "severe") == (tested.hemoglobin_adjusted < 70)).all():
        raise ValueError("DHS severe anemia does not match hemoglobin below 70.")
    if not (
        tested.anemia.isin(["severe", "moderate", "mild"])
        == (tested.hemoglobin_adjusted < 110)
    ).all():
        raise ValueError("DHS anemia does not match hemoglobin below 110.")

    adult = (
        joined.groupby(["wealth_quintile", "pregnant"])
        .apply(lambda df: weighted_avg_and_std(df.hemoglobin_adjusted, weights=df.weight))
        .reset_index()
    )
    index = ["sex", "age_start", "age_end", "pregnant", "wealth_quintile"]
    adult = pd.concat(
        [
            adult.assign(sex="Female", age_start=15, age_end=125),
            adult[adult.pregnant == "not_pregnant"].assign(
                sex="Male", age_start=15, age_end=125
            ),
        ]
    ).set_index(index)
    child = (
        members[members.age <= 5]
        .assign(age_start=0, age_end=5, pregnant="not_pregnant")
        .groupby(index)
        .apply(lambda df: weighted_avg_and_std(df.hemoglobin_adjusted, weights=df.weight))
    )
    child_by_group = child.droplevel(["age_start", "age_end"])
    adult_by_group = adult.droplevel(["age_start", "age_end"]).reindex(child_by_group.index)
    adolescent = child_by_group * 0.5 + adult_by_group * 0.5
    if not adolescent.notnull().all().all():
        raise ValueError(
            "Some DHS adolescent hemoglobin groups have no child or adult value."
        )
    adolescent = adolescent.reset_index().assign(age_start=5, age_end=15).set_index(index)
    return pd.concat([child, adolescent, adult])


def _wealth_quintile_probabilities(members: pd.DataFrame) -> pd.Series:
    """The share of each sex, age group and pregnancy status in each wealth quintile."""
    probabilities = (
        members.groupby(STRATA + ["wealth_quintile"], observed=True).weight.sum()
        / members.groupby(STRATA, observed=True).weight.sum()
    )
    if not np.allclose(probabilities.groupby(STRATA, observed=True).sum(), 1.0):
        raise ValueError("DHS wealth quintile probabilities do not sum to 1 in some groups.")
    return probabilities


def _birth_weight_disparities(births: pd.DataFrame) -> pd.Series:
    """Mean birth weight by wealth quintile."""
    return births.groupby("wealth_quintile").apply(
        lambda df: weighted_avg_and_std(df.birth_weight_kilograms, df.weight)
    )["mean"]


def _one_row_per_repeat(
    df: pd.DataFrame, kept: list[str], repeated: list[str]
) -> pd.DataFrame:
    """One row per repeat of columns that a DHS file repeats with a numeric suffix, as in mm1_01."""
    reshaped = df[[c for c in df.columns if c.split("_")[0] in repeated]].copy()
    reshaped.columns = reshaped.columns.str.split("_", expand=True)
    reshaped[kept] = df[kept]
    reshaped = (
        reshaped.set_index(kept)
        .swaplevel(axis=1)
        .stack(0)
        .reset_index()
        .drop(columns=[f"level_{len(kept)}"])
    )
    return reshaped[kept + repeated]


def _household_death_maternal_mortality_rates(
    path: pathlib.Path, members: pd.DataFrame
) -> pd.Series:
    """Maternal deaths per 1,000 years of exposure by wealth quintile, from household deaths."""
    household_columns = {
        "hv005": "weight",
        "sh70": "any_died",
        "sh71": "num_died",
        "hv270": "wealth_quintile",
    }
    death_columns = {
        "sh73": "sex",
        "sh74u": "age_at_death_unit",
        "sh74n": "age_at_death",
        "sh75m": "month_of_death",
        "sh75y": "year_of_death",
        "sh76": "death_violence_or_accident",
        "sh77": "death_during_pregnancy_or_childbirth",
    }
    columns = list(household_columns) + [
        f"{column}_{number}" for number in range(1, 6) for column in death_columns
    ]
    deaths = _one_row_per_repeat(
        pd.read_stata(path, columns=columns), list(household_columns), list(death_columns)
    ).rename(columns={**household_columns, **death_columns})
    deaths["wealth_quintile"] = data_processing.recode_dhs_wealth_quintile(
        deaths.wealth_quintile
    )
    deaths["weight"] = deaths.weight / 1_000_000

    deaths["age_at_death_years"] = (
        deaths.age_at_death_unit.map({"year": 1, "months": 1 / 12, "days": 1 / 365.25})
        * deaths.age_at_death
    )
    adult_death = (deaths.age_at_death_years >= 15) & (deaths.age_at_death_years < 50)
    deaths["date_of_death"] = deaths.year_of_death.astype(object).replace(
        {"don't know": np.nan}
    ).astype(float) + (deaths.month_of_death.map(MONTHS).astype(float) - 0.5) * (1 / 12)
    deaths["date_of_birth"] = deaths.date_of_death - deaths.age_at_death_years
    deaths["exposure_start"] = np.maximum(deaths.date_of_birth + 15, 2011.0)
    deaths["exposure_end"] = np.minimum(deaths.date_of_birth + 50, deaths.date_of_death)
    deaths["exposure"] = np.maximum(deaths.exposure_end - deaths.exposure_start, 0)
    deaths["weighted_exposure"] = deaths.weight * deaths.exposure
    deaths["maternal_death"] = (
        adult_death
        & (deaths.death_during_pregnancy_or_childbirth == "yes")
        & (deaths.death_violence_or_accident != "yes")
    )

    living = members.copy()
    interview_year = (living.date_of_interview / 12) + 1900
    living["date_of_birth"] = interview_year - living.age
    living["exposure_start"] = np.maximum(living.date_of_birth + 15, 2011.0)
    living["exposure_end"] = np.minimum(living.date_of_birth + 50, interview_year)
    living["exposure"] = np.maximum(living.exposure_end - living.exposure_start, 0)
    living["weighted_exposure"] = living.weight * living.exposure

    data = pd.concat(
        [
            deaths[deaths.sex == "female"][
                ["wealth_quintile", "maternal_death", "weight", "weighted_exposure"]
            ],
            living[living.sex == "Female"][
                ["wealth_quintile", "weight", "weighted_exposure"]
            ].assign(maternal_death=False),
        ],
        ignore_index=True,
    )
    return data.groupby("wealth_quintile").apply(
        lambda df: ((df.maternal_death * df.weight).sum() * 1_000)
        / df.weighted_exposure.sum()
    )


def _sibling_maternal_mortality_rates(path: pathlib.Path) -> pd.Series:
    """Maternal deaths per 1,000 years of exposure by wealth quintile, from sibling histories."""
    respondent_columns = {
        "v008": "interview_date",
        "v190": "wealth_quintile",
        "v005": "weight",
    }
    sibling_columns = {
        "mm1": "sex",
        "mm2": "survival_status",
        "mm3": "current_age",
        "mm4": "date_of_birth",
        "mm8": "date_of_death",
        "mm7": "age_at_death",
        "mm9": "pregnancy_category",
        "mm16": "death_violence_or_accident",
    }
    with pd.io.stata.StataReader(path) as reader:
        file_columns = list(reader.variable_labels())
    columns = [
        c
        for c in file_columns
        if c in respondent_columns or c.split("_")[0] in sibling_columns
    ]
    siblings = _one_row_per_repeat(
        pd.read_stata(path, columns=columns), list(respondent_columns), list(sibling_columns)
    ).rename(columns={**respondent_columns, **sibling_columns})
    siblings["wealth_quintile"] = data_processing.recode_dhs_wealth_quintile(
        siblings.wealth_quintile
    )
    siblings["weight"] = siblings.weight / 1_000_000

    siblings["exposure_start"] = np.maximum(
        siblings.date_of_birth + 12 * 15, siblings.interview_date - 84
    )
    siblings["exposure_end"] = np.minimum(
        np.where(
            siblings.survival_status == "alive",
            siblings.interview_date - 1,
            siblings.date_of_death,
        ),
        siblings.date_of_birth + 12 * 50 - 1,
    )
    siblings["exposure"] = ((siblings.exposure_end - siblings.exposure_start) + 1).clip(
        lower=0
    )
    age_at_death = siblings.date_of_death - siblings.date_of_birth
    siblings["adult_death"] = (
        (siblings.survival_status == "dead")
        & (age_at_death >= 15.0 * 12)
        & (age_at_death < 50.0 * 12)
        & (siblings.exposure > 0)
        & (siblings.date_of_death >= siblings.exposure_start)
        & (siblings.date_of_death <= siblings.exposure_end)
    )
    sisters = siblings[siblings.sex == "female"].copy()
    sisters["maternal_death"] = (
        sisters.adult_death
        & sisters.pregnancy_category.isin(
            ["died during delivery", "died while pregnant", "6 weeks after delivery"]
        )
        & ~sisters.death_violence_or_accident.isin(["violence", "accident"])
    )
    return sisters.groupby("wealth_quintile").apply(
        lambda df: ((df.maternal_death * df.weight).sum() * 1_000)
        / ((df.exposure * df.weight) / 12).sum()
    )


def _general_fertility_rates(births: pd.DataFrame, women: pd.DataFrame) -> pd.Series:
    """Births per 1,000 woman-years in the three years before the interview, by wealth quintile."""
    months_before_interview = births.interview_date - births.birth_date
    birth_in_period = (months_before_interview >= 1) & (months_before_interview <= 36)
    weighted_births = (birth_in_period * births.weight).groupby(births.wealth_quintile).sum()

    exposure_start = np.maximum(women.date_of_birth + 12 * 15, women.interview_date - 36)
    exposure_end = np.minimum(women.interview_date - 1, women.date_of_birth + 12 * 45)
    exposure = ((exposure_end - exposure_start) + 1).clip(lower=0)
    weighted_exposure = (exposure * women.weight).groupby(women.wealth_quintile).sum()
    return weighted_births * 1_000 / (weighted_exposure / 12)


def _maternal_disorders_incidence_disparities(
    maternal_mortality_rates: pd.Series, births: pd.DataFrame, women: pd.DataFrame
) -> pd.Series:
    """The maternal mortality ratio by wealth quintile, for females."""
    ratio = (maternal_mortality_rates / _general_fertility_rates(births, women)).rename_axis(
        "wealth_quintile"
    )
    return ratio.to_frame("value").assign(sex="Female").set_index("sex", append=True)["value"]
