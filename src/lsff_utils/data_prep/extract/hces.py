"""Compute the India HCES 2023-24 consumption tables from the survey's tab exports."""

from __future__ import annotations

import pathlib
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
import statsmodels.api as sm
from sklearn.decomposition import PCA
from statsmodels.stats.weightstats import DescrStatsW

from lsff_utils.data_prep.extract.utilities import (
    EXTRACT_COLUMNS,
    add_age_group,
    to_long,
    weighted_avg_and_std,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

COMMON_ID_COLUMNS = [
    "survey_name",
    "year",
    "fsu_serial_no",
    "sector",
    "state",
    "nss_region",
    "district",
    "stratum",
    "sub_stratum",
    "panel",
    "sub_sample",
    "fod_sub_region",
    "sample_su_no",
    "sample_sub_division_no",
    "second_stage_stratum_no",
    "sample_household_no",
]
"""The columns the tab exports split the 38-character common ID into."""

COMMON_ID_WIDTHS = [4, 4, 5, 1, 2, 3, 2, 2, 2, 2, 1, 4, 2, 1, 1, 2]
"""The fixed width of each common ID column."""

MANIFEST_ROW_COUNTS = {
    1: 261_953,
    2: 1_107_221,
    3: 261_953,
    5: 12_754_437,
    7: 261_953,
    11: 261_953,
}
"""Row counts of each level from the MoSPI manifest, which catch a truncated export."""

CONSUMPTION_COLUMNS = [
    "q_num",
    "level",
    "item_code",
    "consumption_amt_home_produce",
    "consumption_value_home_produce",
    "total_consumption_amt",
    "total_consumption_value",
    "source",
    "multiplier",
]
"""The columns of level 5, which holds consumption."""

POSSESSION_COLUMNS = [
    "tv",
    "radio",
    "laptop",
    "mobile_handset",
    "bicycle",
    "motorcycle",
    "motor_car",
    "trucks",
    "animal_cart",
    "refrigerator",
    "washing_machine",
    "air_conditioner",
]
"""The household possessions in level 11 that predict wealth."""

DEMOGRAPHIC_QUINTILE_GROUPS = ["sex", "age_start", "age_end", "wealth_quintile"]
"""The groups the consumption tables are stratified by."""

ITEM_CODES = {
    "rice": {"pds": [61, 101], "other": [102]},
    "wheat": {"pds": [62, 107], "other": [108]},
    "salt": {"pds": [73, 178], "other": [170]},
}
"""Each vehicle's item codes, split into public distribution system (PDS) and other sources."""

PURCHASE_SOURCES = [1, 3]
"""The level 5 source codes for "only purchase" and "both purchase and home-grown"."""

HCES_COLUMNS = [column for column in EXTRACT_COLUMNS if column != "pregnant"]
"""The columns of the HCES extract: no `pregnant`, because HCES does not record pregnancy."""


def extract_tables(settings: Mapping) -> pd.DataFrame:
    """The HCES extract rows of every vehicle in one location's survey files, with no location.

    The rows have the columns in `HCES_COLUMNS`.
    """
    directory = pathlib.Path(settings["directory"])
    files = {int(level): directory / name for level, name in settings["level_files"].items()}
    households, members_raw = _load_households(files)
    households["wealth_quintile"] = _assign_wealth_quintiles(households)
    members = _add_total_meals(_load_household_members(members_raw, households))
    item_codes = [
        code for codes in ITEM_CODES.values() for code in codes["pds"] + codes["other"]
    ]
    consumption = _read_consumption(files, item_codes)
    tables = []
    for vehicle, codes in ITEM_CODES.items():
        vehicle_consumption = consumption[
            consumption.item_code.isin(codes["pds"] + codes["other"])
        ].reset_index(drop=True)
        vehicle_tables = _rice_tables if vehicle == "rice" else _purchased_vehicle_tables
        for metric, values in vehicle_tables(
            vehicle_consumption, households, members, codes["pds"]
        ).items():
            tables.append(to_long(values, metric, vehicle, HCES_COLUMNS))
    return pd.concat(tables, ignore_index=True)


def _build_common_id(df: pd.DataFrame) -> pd.Series:
    """Reassemble the 38-character common ID from its columns."""
    common_id = ""
    for column, width in zip(COMMON_ID_COLUMNS, COMMON_ID_WIDTHS):
        fill_value, side = "0", "left"
        if column in ("sample_su_no", "sample_sub_division_no", "panel"):
            fill_value, side = " ", "right"
        values = df[column].fillna(fill_value).str.pad(width, fillchar=fill_value, side=side)
        if not (values.str.len() == width).all():
            raise ValueError(
                f"HCES common ID field {column} is longer than {width} characters."
            )
        common_id = common_id + values
    return common_id


def _check_one_row_per_household(df: pd.DataFrame, level: int) -> None:
    """Raise an error when an HCES household level has more than one row for a household."""
    if not df.common_id.is_unique:
        raise ValueError(f"HCES level {level} has more than one row for some households.")


def _read_hces_level(
    files: Mapping[int, pathlib.Path],
    level: int,
    names: list[str],
    keep_id_fields: bool = False,
    row_filter: Callable[[pd.DataFrame], pd.DataFrame] | None = None,
) -> pd.DataFrame:
    """Read one level's tab export, with the common ID rebuilt from its first 16 columns."""
    kwargs = dict(
        sep="\t",
        header=None,
        names=COMMON_ID_COLUMNS + names,
        dtype={c: str for c in COMMON_ID_COLUMNS},
    )
    if row_filter is None:
        df = pd.read_csv(files[level], **kwargs)
        n_rows = len(df)
    else:
        chunks, n_rows = [], 0
        for chunk in pd.read_csv(files[level], chunksize=2_000_000, **kwargs):
            n_rows += len(chunk)
            chunks.append(row_filter(chunk))
        df = pd.concat(chunks, ignore_index=True)
    if n_rows != MANIFEST_ROW_COUNTS[level]:
        raise ValueError(
            f"HCES level {level} has {n_rows} rows, but the manifest lists "
            f"{MANIFEST_ROW_COUNTS[level]}. The export may be truncated."
        )
    df.insert(0, "common_id", _build_common_id(df))
    if not keep_id_fields:
        df = df.drop(columns=COMMON_ID_COLUMNS)
    return df


def _read_consumption(
    files: Mapping[int, pathlib.Path], item_codes: list[int]
) -> pd.DataFrame:
    """Level 5 (consumption), with only the given item codes."""
    return _read_hces_level(
        files,
        5,
        names=CONSUMPTION_COLUMNS,
        row_filter=lambda df: df[df.item_code.isin(item_codes)],
    )


def _read_level_3(files: Mapping[int, pathlib.Path]) -> pd.DataFrame:
    """Level 3: household characteristics, with land, dwelling and energy codes decoded."""
    level_3 = _read_hces_level(
        files,
        3,
        names=[
            "questionnaire_no",
            "level",
            "hh_size",
            "household_member_economic_activity_last_365_days",
            "nco_2015_code",
            "nic_2008_code",
            "max_income_source_last_365_days",
            "major_income_source_self_employment_sector",
            "major_income_regular_wage_sector",
            "major_income_casual_labour_sector",
            "household_type",
            "head_religion",
            "head_social_group",
            "land_ownership",
            "land_type",
            "total_owned_land_area",
            "has_dwelling",
            "dwelling_unit_type",
            "cooking_energy_source",
            "lighting_energy_source",
            "ration_card_type",
            "rural_rent_rate_availability",
            "pmgky_benefit",
            "multiplier",
        ],
    )
    _check_one_row_per_household(level_3, 3)
    for column in ["land_ownership", "has_dwelling"]:
        level_3[column] = level_3[column].map({1: 1.0, 2: 0.0}).astype(float)
    level_3.loc[level_3.land_ownership == 0, "total_owned_land_area"] = 0
    level_3["dwelling_unit_type"] = level_3.dwelling_unit_type.map(
        {1: "owned", 2: "hired", 3: "others"}
    )
    level_3["house_ownership"] = (level_3.has_dwelling == 1) & (
        level_3.dwelling_unit_type == "owned"
    )
    level_3["cooking_energy_source"] = level_3.cooking_energy_source.map(
        {
            1: "firewood",
            2: "liquid petroleum gas",
            3: "other natural gas",
            4: "dung",
            5: "kerosene",
            6: "coal",
            7: "gobar",
            8: "other biogas",
            10: "charcoal",
            11: "electricity",
            12: "no cooking",
            9: "other",
        }
    )
    level_3["lighting_energy_source"] = level_3.lighting_energy_source.map(
        {
            1: "electricity",
            2: "kerosene",
            3: "other oil",
            4: "gas",
            5: "candle",
            6: "no lighting",
            9: "other",
        }
    )
    return level_3


def _read_level_2(files: Mapping[int, pathlib.Path]) -> pd.DataFrame:
    """Level 2: one row per household member."""
    return _read_hces_level(
        files,
        2,
        names=[
            "questionnaire_no",
            "level",
            "person_serial_no",
            "relation_to_head_code",
            "gender",
            "age_years",
            "marital_status_code",
            "highest_education_level_code",
            "total_years_education",
            "internet_use_last_30_days",
            "days_away_from_home_last_30_days",
            "usual_daily_meals",
            "meals_from_school_balwadi_last_30_days",
            "meals_from_employer_last_30_days",
            "meals_others_last_30_days",
            "meals_paid_last_30_days",
            "meals_at_home_last_30_days",
            "member_status_on_revisit",
            "fdq_orig_number",
            "multiplier",
        ],
    )


def _read_level_7(
    files: Mapping[int, pathlib.Path], members_raw: pd.DataFrame
) -> pd.DataFrame:
    """Level 7: household benefits, with whether any member used the internet."""
    level_7 = _read_hces_level(
        files,
        7,
        names=[
            "questionnaire_no",
            "level",
            "kerosene",
            "lpg_subsidy",
            "num_lpg_subsidy",
            "free_electricity",
            "attend_education",
            "num_attend_govt_ed",
            "num_attend_priv_ed",
            "free_textbooks",
            "num_free_textbooks",
            "free_stationary",
            "num_free_stationary",
            "free_school_bag",
            "num_free_school_bag",
            "other_free_items",
            "num_other_free_items",
            "fee_waiver",
            "num_fee_waiver",
            "pmjay_beneficiary",
            "num_pmjay_beneficiaries",
            "hospitalization_last_365_days",
            "medical_treatment_benefit",
            "num_medical_benefit",
            "medical_benefit_amount",
            "online_purchase_1",
            "online_purchase_2",
            "online_purchase_3",
            "online_purchase_4",
            "online_purchase_5",
            "multiplier",
        ],
    )
    _check_one_row_per_household(level_7, 7)
    internet = (
        (members_raw.internet_use_last_30_days == 1)
        .astype(float)
        .groupby(members_raw.common_id)
        .max()
        .rename("internet")
    )
    return level_7.merge(internet, on="common_id", how="left", validate="1:1")


def _read_level_11(files: Mapping[int, pathlib.Path]) -> pd.DataFrame:
    """Level 11: household possessions, with a missing answer read as not owned."""
    level_11 = _read_hces_level(
        files,
        11,
        names=[
            "questionnaire_no",
            "level",
            "online_clothing",
            "online_footwear",
            "online_furniture",
            "online_mobile_handset",
            "online_personal_goods",
            "online_recreation_goods",
            "online_cooking_household",
            "online_crockery",
            "online_sports_goods",
            "online_med_equip",
            "online_bedding",
            "free_laptop",
            "num_free_laptop",
            "free_tablet",
            "num_free_tablet",
            "free_mobile",
            "num_free_mobile",
            "free_bicycle",
            "num_free_bicycle",
            "free_motorcycle",
            "num_free_motorcycle",
            "free_clothing",
            "num_free_clothing",
            "free_footwear",
            "num_free_footwear",
            "other_free_items_dgq",
            "num_other_free_items_dgq",
            *POSSESSION_COLUMNS,
            "multichannel_tv_type",
            "multiplier",
        ],
    )
    _check_one_row_per_household(level_11, 11)
    for column in POSSESSION_COLUMNS:
        level_11[column] = level_11[column].fillna(0.0)
    return level_11


def _load_households(files: Mapping[int, pathlib.Path]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One row per household from the household levels, and the level 2 member rows."""
    level_1 = _read_hces_level(
        files,
        1,
        names=[
            "questionnaire_no",
            "level",
            "survey_code",
            "reason_for_substitution_code",
            "multiplier",
        ],
        keep_id_fields=True,
    )
    _check_one_row_per_household(level_1, 1)
    members_raw = _read_level_2(files)
    level_specific = ["level", "questionnaire_no"]
    households = level_1.drop(columns=level_specific)
    for level in [
        _read_level_3(files),
        _read_level_7(files, members_raw),
        _read_level_11(files),
    ]:
        level = level.drop(columns=level_specific)
        common_columns = (set(households.columns) & set(level.columns)) - {"common_id"}
        households = households.merge(level, on="common_id", validate="1:1", how="outer")
        for column in common_columns:
            if not (households[f"{column}_x"] == households[f"{column}_y"]).all():
                raise ValueError(f"HCES household levels disagree on {column}.")
            households[column] = households[f"{column}_x"]
            households = households.drop(columns=[f"{column}_x", f"{column}_y"])
    households["sector"] = households.sector.map({"1": "rural", "2": "urban"})
    return households, members_raw


def _assign_wealth_quintiles(households: pd.DataFrame) -> pd.Series:
    """Each household's wealth quintile from a population-weighted asset index fit by sector."""
    wealth_info = households[
        [
            "sector",
            "hh_size",
            "multiplier",
            "land_ownership",
            "has_dwelling",
            "house_ownership",
            "cooking_energy_source",
            "lighting_energy_source",
            "internet",
            *POSSESSION_COLUMNS,
        ]
    ].copy()
    for column in ["cooking_energy_source", "lighting_energy_source"]:
        dummies = pd.get_dummies(wealth_info[column], prefix=column)
        wealth_info = pd.concat([wealth_info.drop(column, axis=1), dummies], axis=1)

    non_predictors = ["sector", "multiplier", "hh_size"]
    predictors = [c for c in wealth_info.columns if c not in non_predictors]

    pca = PCA(n_components=1)
    pca.fit(wealth_info.drop(columns=non_predictors).dropna(how="any"))
    wealth_info["common_score"] = pca.transform(wealth_info.drop(columns=non_predictors))

    for sector in ["urban", "rural"]:
        rows = wealth_info.sector == sector
        pca = PCA(n_components=1)
        pca.fit(wealth_info[rows][predictors].dropna(how="any"))
        wealth_info.loc[rows, f"{sector}_score"] = pca.transform(
            wealth_info[rows][predictors]
        )

    for sector in ["urban", "rural"]:
        rows = wealth_info.sector == sector
        sector_score = sm.add_constant(wealth_info[rows][[f"{sector}_score"]])
        fit = sm.OLS(wealth_info[rows][["common_score"]], sector_score).fit()
        wealth_info.loc[rows, "combined_score"] = fit.predict(sector_score)

    cutoffs = DescrStatsW(
        data=wealth_info.combined_score, weights=wealth_info.hh_size * wealth_info.multiplier
    ).quantile(probs=np.linspace(0, 1, 6))
    quintile = pd.cut(
        wealth_info.combined_score, cutoffs, labels=[1, 2, 3, 4, 5], include_lowest=True
    )
    if not quintile.notnull().all():
        raise ValueError("Some HCES households have no wealth quintile.")
    return quintile


def _load_household_members(
    members_raw: pd.DataFrame, households: pd.DataFrame
) -> pd.DataFrame:
    """One row per member with complete data, with sex, age group and wealth quintile."""
    members = members_raw[
        ["common_id", "gender", "age_years", "multiplier"]
        + [c for c in members_raw.columns if "meals" in c]
    ].copy()
    for column in [
        "meals_from_school_balwadi_last_30_days",
        "meals_from_employer_last_30_days",
        "meals_others_last_30_days",
        "meals_paid_last_30_days",
    ]:
        members[column] = members[column].fillna(0)
    members = members.dropna(how="any").copy()
    members["gender"] = members.gender.map({1: "Male", 2: "Female", 3: "Transgender"})
    members = members.merge(
        households[["common_id", "wealth_quintile"]],
        on="common_id",
        validate="m:1",
        how="left",
    )
    if not members.wealth_quintile.notnull().all():
        raise ValueError("Some HCES household members have no household wealth quintile.")
    members["sex"] = members.gender.replace({"Transgender": np.nan})
    add_age_group(members, members.age_years)
    return members


def _add_total_meals(members: pd.DataFrame) -> pd.DataFrame:
    """Add each member's total meals in the last 30 days, at home and away."""
    members["meals"] = (
        members.meals_at_home_last_30_days.fillna(0)
        + members.meals_from_employer_last_30_days.fillna(0)
        + members.meals_from_school_balwadi_last_30_days.fillna(0)
        + members.meals_paid_last_30_days.fillna(0)
        + members.meals_others_last_30_days.fillna(0)
    )
    return members


def _weighted_summary(
    df: pd.DataFrame,
    values: Callable[[pd.DataFrame], object],
    weights: Callable[[pd.DataFrame], object] = lambda df: df.multiplier,
    by: list[str] = DEMOGRAPHIC_QUINTILE_GROUPS,
) -> pd.DataFrame:
    """Weighted mean and SD of values(group) within each group."""
    return (
        df.groupby(by, observed=True)
        .apply(lambda group: weighted_avg_and_std(values(group), weights=weights(group)))
        .sort_index()
    )


def _household_amounts(consumption: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    """Level 5 rows with numeric amounts, and which rows come from a purchase source."""
    consumption = consumption.copy()
    consumption["total_consumption_amt"] = consumption.total_consumption_amt.astype(float)
    consumption[
        "consumption_amt_home_produce"
    ] = consumption.consumption_amt_home_produce.astype(float)
    consumption = consumption.fillna(0)
    return consumption, consumption.source.isin(PURCHASE_SOURCES)


def _per_meal_amount(
    consumption: pd.DataFrame, members: pd.DataFrame, amount: str
) -> pd.DataFrame:
    """Add each household's amount per meal eaten at home, capped at the 95th percentile."""
    household_meals = members.groupby("common_id").meals_at_home_last_30_days.sum()
    consumption = consumption.merge(
        household_meals, on="common_id", validate="1:1", how="left"
    )
    consumption = consumption.dropna(how="any").copy()
    per_meal = np.where(
        consumption[amount] == 0,
        0.0,
        consumption[amount] / consumption.meals_at_home_last_30_days,
    )
    consumption["per_meal_kg"] = per_meal
    consumption["per_meal_kg"] = consumption.per_meal_kg.clip(
        upper=np.percentile(consumption.per_meal_kg, 95)
    )
    return consumption


def _consumption_tables(members: pd.DataFrame, g_per_day: str) -> dict[str, pd.Series]:
    """The share of people who eat a vehicle, and the mean and SD of the amount they eat."""
    any_consumption = _weighted_summary(
        members,
        lambda df: np.where(df[g_per_day].notnull(), df[g_per_day] > 0, np.nan),
    )
    amount = _weighted_summary(members, lambda df: df[g_per_day])
    return {
        "vehicle_consumption_any": any_consumption["mean"],
        "vehicle_consumption_amount_mean": amount["mean"],
        "vehicle_consumption_amount_sd": amount["sd"],
    }


def _purchased_vehicle_tables(
    consumption: pd.DataFrame,
    households: pd.DataFrame,
    members: pd.DataFrame,
    pds_codes: list[int],
) -> dict[str, pd.Series]:
    """Consumption and the proportion purchased of a vehicle where all PDS supply counts as bought."""
    consumption, purchased = _household_amounts(consumption)
    is_pds = consumption.item_code.isin(pds_codes)
    consumption["amount"] = consumption.total_consumption_amt
    consumption["amount_purchased"] = np.where(
        is_pds,
        consumption.total_consumption_amt,
        np.where(
            purchased,
            consumption.total_consumption_amt - consumption.consumption_amt_home_produce,
            0.0,
        ),
    )
    consumption["amount_non_purchased"] = consumption.amount - consumption.amount_purchased
    consumption = consumption.groupby("common_id")[
        ["amount", "amount_purchased", "amount_non_purchased"]
    ].sum()
    consumption["proportion_purchased"] = (
        consumption.amount_purchased / consumption.amount
    ).clip(0, 1)
    consumption = consumption.reindex(households.common_id).fillna(0).reset_index()
    consumption = _per_meal_amount(consumption, members, "amount")

    members = members.merge(
        consumption[["common_id", "per_meal_kg", "proportion_purchased"]],
        on="common_id",
        how="left",
        validate="m:1",
    )
    members["amount"] = members.meals * members.per_meal_kg
    if not (members.meals >= members.meals_at_home_last_30_days).all():
        raise ValueError("Some HCES members have fewer meals in total than meals at home.")
    members["g_per_day"] = members.amount / 30 * 1_000

    tables = _consumption_tables(members, "g_per_day")
    tables["proportion_purchased"] = _weighted_summary(
        members,
        lambda df: df.proportion_purchased,
        weights=lambda df: df.multiplier * df.amount,
    )["mean"]
    return tables


def _rice_tables(
    consumption: pd.DataFrame,
    households: pd.DataFrame,
    members: pd.DataFrame,
    pds_codes: list[int],
) -> dict[str, pd.Series]:
    """Rice consumption, and the government rice shares and non-government proportion purchased."""
    consumption, purchased = _household_amounts(consumption)
    is_pds = consumption.item_code.isin(pds_codes)
    consumption["pds_rice"] = np.where(is_pds, consumption.total_consumption_amt, 0.0)
    consumption["non_pds_rice_purchased"] = np.where(
        is_pds,
        0.0,
        np.where(
            purchased,
            consumption.total_consumption_amt - consumption.consumption_amt_home_produce,
            0.0,
        ),
    )
    consumption["non_pds_rice_non_purchased"] = (
        consumption.total_consumption_amt
        - consumption.pds_rice
        - consumption.non_pds_rice_purchased
    )
    consumption = consumption.groupby("common_id")[
        ["pds_rice", "non_pds_rice_purchased", "non_pds_rice_non_purchased"]
    ].sum()
    consumption["rice"] = consumption.sum(axis=1)
    consumption["proportion_non_pds_purchased"] = (
        consumption.non_pds_rice_purchased / (consumption.rice - consumption.pds_rice)
    ).clip(0, 1)
    consumption = consumption.reindex(households.common_id).fillna(0).reset_index()
    consumption = _per_meal_amount(consumption, members, "rice")
    consumption["pds_per_meal_kg"] = consumption.per_meal_kg * (
        consumption.pds_rice / consumption.rice
    )

    m = members.merge(
        consumption[
            ["common_id", "per_meal_kg", "pds_per_meal_kg", "proportion_non_pds_purchased"]
        ],
        on="common_id",
        how="left",
        validate="m:1",
    )
    government_meals = m.meals_from_school_balwadi_last_30_days
    non_government_meals = m.meals - m.meals_at_home_last_30_days - government_meals
    if not (non_government_meals[non_government_meals.notnull()] >= 0).all():
        raise ValueError(
            "Some HCES members have more meals at home and from school than meals in total."
        )

    m["rice_at_home"] = m.meals_at_home_last_30_days * m.per_meal_kg
    rice_in_government_meals = government_meals * m.per_meal_kg
    rice_in_non_government_meals = non_government_meals * m.per_meal_kg
    m["rice"] = m.meals * m.per_meal_kg
    if not np.allclose(
        m.rice_at_home + rice_in_government_meals + rice_in_non_government_meals,
        m.rice,
        rtol=0,
        atol=1e-5,
    ):
        raise ValueError("HCES rice at home and in meals away does not add up to total rice.")

    government_rice_at_home = m.meals_at_home_last_30_days * m.pds_per_meal_kg
    known = government_rice_at_home.notnull()
    if not (government_rice_at_home[known] <= m.rice_at_home[known]).all():
        raise ValueError(
            "Some HCES members eat more government rice at home than rice at home."
        )
    government_rice_in_non_government_meals = non_government_meals * m.pds_per_meal_kg
    m["government_rice"] = (
        government_rice_at_home
        + government_meals * m.per_meal_kg
        + government_rice_in_non_government_meals
    )
    known = m.government_rice.notnull()
    if not (m.government_rice[known] <= m.rice[known] + 1e-6).all():
        raise ValueError("Some HCES members eat more government rice than rice.")
    m.loc[known, "government_rice"] = m.loc[known, "government_rice"].clip(
        upper=m.loc[known, "rice"]
    )

    m["non_government_rice"] = m.rice - m.government_rice
    non_government_rice_at_home = m.rice_at_home - government_rice_at_home
    non_government_rice_in_non_government_meals = (
        rice_in_non_government_meals - government_rice_in_non_government_meals
    )
    if not (
        ~known
        | np.isclose(
            non_government_rice_at_home + non_government_rice_in_non_government_meals,
            m.non_government_rice,
            rtol=0,
            atol=1e-6,
        )
    ).all():
        raise ValueError(
            "HCES non-government rice at home and away does not add up to non-government rice."
        )

    m["proportion_government"] = m.government_rice / m.rice
    m["proportion_non_government_rice_purchased"] = (
        m.proportion_non_pds_purchased * non_government_rice_at_home
        + m.proportion_non_pds_purchased * non_government_rice_in_non_government_meals
    ) / m.non_government_rice
    known = m.proportion_non_government_rice_purchased.notnull()
    if not (
        m.loc[known, "proportion_non_government_rice_purchased"]
        .between(-1e-6, 1 + 1e-6)
        .all()
    ):
        raise ValueError(
            "Some HCES proportions of non-government rice purchased are outside 0 to 1."
        )
    m.loc[known, "proportion_non_government_rice_purchased"] = m.loc[
        known, "proportion_non_government_rice_purchased"
    ].clip(lower=0, upper=1)
    m["g_per_day"] = m.rice / 30 * 1_000

    tables = _consumption_tables(m, "g_per_day")

    def government_share(condition: Callable[[pd.Series], pd.Series]) -> pd.Series:
        """The share of people whose proportion of government rice meets condition."""
        return _weighted_summary(
            m,
            lambda df: np.where(
                df.proportion_government.notnull(),
                condition(df.proportion_government).astype(float),
                np.nan,
            ),
        )["mean"]

    tables["share_eating_any_government_rice"] = government_share(lambda p: p > 0)
    tables["share_eating_only_government_rice"] = government_share(lambda p: p == 1)
    partial = _weighted_summary(
        m[(m.proportion_government > 0) & (m.proportion_government < 1)],
        lambda df: df.proportion_government,
    )
    tables["partial_coverage_amount_mean"] = partial["mean"]
    tables["partial_coverage_amount_sd"] = partial["sd"]
    tables["proportion_government_rice"] = _weighted_summary(
        m, lambda df: df.proportion_government, weights=lambda df: df.multiplier * df.rice
    )["mean"]
    tables["non_government_rice_proportion_purchased"] = _weighted_summary(
        m,
        lambda df: df.proportion_non_government_rice_purchased,
        weights=lambda df: df.multiplier * df.non_government_rice,
    )["mean"]
    return tables
