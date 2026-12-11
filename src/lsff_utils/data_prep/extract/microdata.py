"""Write the HCES and DHS microdata extracts, and record the survey settings they came from."""

import importlib
import pathlib
from collections.abc import Mapping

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

RECORD_COLUMNS = ["survey", "location", "setting", "value"]
"""The columns of microdata_sources.csv."""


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


def write_extract(df: pd.DataFrame, path: str | pathlib.Path) -> None:
    """Write extract rows to path in a fixed order, so the same rows give the same file."""
    df = df.copy()
    for column in ["age_start", "age_end"]:
        df[column] = df[column].astype(float)
    df["wealth_quintile"] = pd.to_numeric(df.wealth_quintile.astype(object)).astype("Int64")
    duplicated = df.duplicated(KEY_COLUMNS)
    if duplicated.any():
        raise ValueError(f"The extract has duplicate rows:\n{df[duplicated]}")
    df.sort_values(KEY_COLUMNS, na_position="first").to_csv(
        path, index=False, lineterminator="\n"
    )


def _flatten(settings: Mapping, prefix: str = "") -> list[tuple[str, object]]:
    """Nested settings as (key, value) pairs, with the keys of nested levels joined by dots."""
    pairs = []
    for key, value in settings.items():
        name = f"{prefix}{key}"
        if isinstance(value, Mapping):
            pairs += _flatten(value, f"{name}.")
        else:
            pairs.append((name, value))
    return pairs


def flatten_settings(survey: str, settings: Mapping[str, Mapping]) -> pd.DataFrame:
    """The settings of every location of a survey as rows of microdata_sources.csv."""
    rows = [
        {"survey": survey, "location": location, "setting": setting, "value": str(value)}
        for location, location_settings in settings.items()
        for setting, value in _flatten(location_settings)
    ]
    return pd.DataFrame(rows, columns=RECORD_COLUMNS)


def _read_record(record: str | pathlib.Path) -> pd.DataFrame:
    """The rows of microdata_sources.csv, or no rows when it does not exist."""
    record = pathlib.Path(record)
    if not record.exists():
        return pd.DataFrame(columns=RECORD_COLUMNS)
    return pd.read_csv(record, dtype=str, keep_default_na=False)


def settings_changed(
    survey: str, settings: Mapping[str, Mapping], record: str | pathlib.Path
) -> bool:
    """Whether a survey's settings differ from the ones recorded for its extract."""
    table = _read_record(record)
    recorded = table[table.survey == survey]
    current = flatten_settings(survey, settings)
    return set(map(tuple, current.astype(str).values)) != set(
        map(tuple, recorded.astype(str).values)
    )


def record_settings(
    record: str | pathlib.Path, survey: str, settings: Mapping[str, Mapping]
) -> None:
    """Replace a survey's rows of microdata_sources.csv with its current settings."""
    table = _read_record(record)
    table = pd.concat([table[table.survey != survey], flatten_settings(survey, settings)])
    table.sort_values(RECORD_COLUMNS[:3]).to_csv(record, index=False, lineterminator="\n")


def extract(
    survey: str,
    settings: Mapping[str, Mapping],
    extracts: str | pathlib.Path,
    record: str | pathlib.Path,
) -> None:
    """Extract a survey to extracts/<survey>_long.csv, then record the settings it used."""
    survey_module = importlib.import_module(f"lsff_utils.data_prep.extract.{survey}")
    write_extract(
        survey_module.extract(settings), pathlib.Path(extracts) / f"{survey}_long.csv"
    )
    record_settings(record, survey, settings)
