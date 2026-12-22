"""Write the HCES and DHS microdata extracts, and record the survey settings they came from."""

import pathlib
from collections.abc import Mapping

import pandas as pd

from lsff_utils.data_prep.extract.utilities import KEY_COLUMNS

RECORD_COLUMNS = ["survey", "location", "setting", "value"]
"""The columns of microdata_sources.csv."""


def _write_extract(df: pd.DataFrame, path: str | pathlib.Path) -> None:
    """Write extract rows to path in a fixed order, so the same rows give the same file.

    The rows may leave out key columns that the survey does not have, such as `pregnant`.
    """
    df = df.copy()
    key_columns = [column for column in KEY_COLUMNS if column in df.columns]
    for column in ["age_start", "age_end"]:
        df[column] = df[column].astype(float)
    df["wealth_quintile"] = pd.to_numeric(df.wealth_quintile.astype(object)).astype("Int64")
    duplicated = df.duplicated(key_columns)
    if duplicated.any():
        raise ValueError(f"The extract has duplicate rows:\n{df[duplicated]}")
    df.sort_values(key_columns, na_position="first").to_csv(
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


def _flatten_settings(survey: str, settings: Mapping[str, Mapping]) -> pd.DataFrame:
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
    current = _flatten_settings(survey, settings)
    return set(map(tuple, current.astype(str).values)) != set(
        map(tuple, recorded.astype(str).values)
    )


def _record_settings(
    record: str | pathlib.Path, survey: str, settings: Mapping[str, Mapping]
) -> None:
    """Replace a survey's rows of microdata_sources.csv with its current settings."""
    table = _read_record(record)
    table = pd.concat([table[table.survey != survey], _flatten_settings(survey, settings)])
    table.sort_values(RECORD_COLUMNS[:3]).to_csv(record, index=False, lineterminator="\n")


def extract(
    survey: str,
    settings: Mapping[str, Mapping],
    extracts: str | pathlib.Path,
    record: str | pathlib.Path,
) -> None:
    """Extract every location of a survey to extracts/<survey>_long.csv, then record its settings."""
    from lsff_utils.data_prep.extract import dhs, hces

    extractors = {"dhs": dhs.extract_tables, "hces": hces.extract_tables}
    if survey not in extractors:
        raise ValueError(f"No extractor for microdata survey '{survey}'.")
    rows = pd.concat(
        [
            extractors[survey](location_settings).assign(location=location)
            for location, location_settings in settings.items()
        ],
        ignore_index=True,
    )
    _write_extract(rows, pathlib.Path(extracts) / f"{survey}_long.csv")
    _record_settings(record, survey, settings)
