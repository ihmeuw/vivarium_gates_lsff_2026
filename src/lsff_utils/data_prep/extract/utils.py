"""Helpers that the HCES and DHS extractors share, and the format of a microdata extract."""

import numpy as np
import pandas as pd

EXTRACT_COLUMNS = [
    "location",
    "vehicle",
    "metric",
    "sex",
    "age_start",
    "age_end",
    "pregnant",
    "wealth_quintile",
    "value",
]
"""The columns of a microdata extract, which holds one value per row."""

KEY_COLUMNS = EXTRACT_COLUMNS[:-1]
"""The columns that identify a row of a microdata extract."""


def weighted_avg_and_std(values, weights) -> pd.Series:
    """The weighted mean and standard deviation of the values that are not NaN."""
    is_nan = np.isnan(values)
    values = values[~is_nan]
    weights = weights[~is_nan].astype(float)
    average = np.average(values, weights=weights)
    variance = np.average((values - average) ** 2, weights=weights)
    return pd.Series({"mean": average, "sd": np.sqrt(variance)})


def to_long(
    values: pd.Series, location: str, metric: str, vehicle: str | None = None
) -> pd.DataFrame:
    """One metric's values, indexed by some of the extract's stratum columns, as extract rows."""
    df = values.rename("value").reset_index()
    unknown = set(df.columns) - set(EXTRACT_COLUMNS)
    if unknown:
        raise ValueError(
            f"{metric} has columns that are not extract columns: {sorted(unknown)}"
        )
    return df.assign(location=location, vehicle=vehicle, metric=metric).reindex(
        columns=EXTRACT_COLUMNS
    )
