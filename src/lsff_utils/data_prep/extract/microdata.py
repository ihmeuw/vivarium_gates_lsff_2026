"""Write the HCES and DHS microdata extracts, and record the survey settings they came from."""

import json
import pathlib
from collections.abc import Mapping

import pandas as pd

from lsff_utils.data_prep import layout
from lsff_utils.data_prep.extract.utilities import KEY_COLUMNS


def needs_extraction(
    survey: str, location: str, settings: Mapping, extracts_dir: pathlib.Path
) -> bool:
    """Return whether a survey and location has no extract of its current settings.

    That is so if it has no settings record, or if its settings differ from the record. The
    order of the settings does not matter.

    Parameters
    ----------
    survey
        The name of the survey, such as `dhs`.
    location
        The location, such as `nigeria`.
    settings
        The settings of the survey in the `microdata` section of the location.
    extracts_dir
        The directory of the extracts. `layout.get_microdata_record_file` gives the path of
        the record in it.
    """
    record_path = extracts_dir / layout.get_microdata_record_file(survey, location)
    return not record_path.exists() or record_path.read_text() != _format_record(settings)


def extract(
    survey: str, location: str, settings: Mapping, extracts_dir: pathlib.Path
) -> None:
    """Extract one survey of one location, and then record the settings it came from.

    The extract has the column `location`. The record holds the settings as JSON. The files of
    other surveys and locations do not change.

    Parameters
    ----------
    survey
        The name of the survey, such as `dhs`.
    location
        The location, such as `nigeria`.
    settings
        The settings of the survey in the `microdata` section of the location.
    extracts_dir
        The directory of the extracts. `layout.get_microdata_extract_file` and
        `layout.get_microdata_record_file` give the paths in it. The directory of the
        location is created if it does not exist.

    Raises
    ------
    ValueError
        If the survey has no extractor, or if the extract has duplicate rows. No file is
        written.
    """
    # The Snakefile imports this module on every run, and the extractors are slow to import
    from lsff_utils.data_prep.extract import dhs, hces

    extractors = {"dhs": dhs.extract_tables, "hces": hces.extract_tables}
    if survey not in extractors:
        raise ValueError(f"There is no extractor for the survey '{survey}'.")
    rows = extractors[survey](settings).assign(location=location)
    _write_extract(rows, extracts_dir / layout.get_microdata_extract_file(survey, location))
    # The record is last, so `needs_extraction` stays True if the extract fails
    record_path = extracts_dir / layout.get_microdata_record_file(survey, location)
    record_path.write_text(_format_record(settings))


def _format_record(settings: Mapping) -> str:
    """Return the text of a settings record: the settings as JSON, sorted by name."""
    return json.dumps(settings, indent=2, sort_keys=True) + "\n"


def _write_extract(df: pd.DataFrame, path: str | pathlib.Path) -> None:
    """Write extract rows to path in a fixed order, so the same rows give the same file.

    The rows may leave out key columns that the survey does not have, such as `pregnant`.
    The directory of the path is created if it does not exist. Raise a ValueError, and
    create nothing, if there are duplicate rows.
    """
    df = df.copy()
    key_columns = [column for column in KEY_COLUMNS if column in df.columns]
    for column in ["age_start", "age_end"]:
        df[column] = df[column].astype(float)
    df["wealth_quintile"] = pd.to_numeric(df.wealth_quintile.astype(object)).astype("Int64")
    duplicated = df.duplicated(key_columns)
    if duplicated.any():
        raise ValueError(f"The extract has duplicate rows:\n{df[duplicated]}")
    pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
    df.sort_values(key_columns, na_position="first").to_csv(
        path, index=False, lineterminator="\n"
    )
