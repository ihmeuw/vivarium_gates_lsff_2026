"""Helpers that the HCES and DHS extractors share, and the format of a microdata extract."""

from collections.abc import Sequence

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

AGE_BIN_EDGES = [0, 5, 15, 30, 50, 125]
"""The edges of the age groups of a microdata extract, in years."""


def add_age_group(df: pd.DataFrame, age: pd.Series) -> None:
    """Set age_start and age_end on df to the bounds of each age's group in AGE_BIN_EDGES."""
    age_group = pd.IntervalIndex(pd.cut(age, AGE_BIN_EDGES, right=False, include_lowest=True))
    df["age_start"] = age_group.left
    df["age_end"] = age_group.right


def weighted_avg_and_std(values, weights) -> pd.Series:
    """The weighted mean and standard deviation of the values that are not NaN."""
    is_nan = np.isnan(values)
    values = values[~is_nan]
    weights = weights[~is_nan].astype(float)
    average = np.average(values, weights=weights)
    variance = np.average((values - average) ** 2, weights=weights)
    return pd.Series({"mean": average, "sd": np.sqrt(variance)})


def to_long(
    values: pd.Series,
    metric: str,
    vehicle: str | None = None,
    columns: Sequence[str] = EXTRACT_COLUMNS,
) -> pd.DataFrame:
    """One metric's values, indexed by some of its stratum columns, as rows with no location.

    The rows have the given columns, which are the extract's columns.
    """
    df = values.rename("value").reset_index()
    unknown = set(df.columns) - set(columns)
    if unknown:
        raise ValueError(
            f"{metric} has columns that are not extract columns: {sorted(unknown)}"
        )
    return df.assign(vehicle=vehicle, metric=metric).reindex(columns=list(columns))
