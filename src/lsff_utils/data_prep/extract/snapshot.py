"""Write the GF and literature snapshots, and record their workbooks in sources.csv."""

import datetime
import hashlib
import pathlib
from typing import Callable

import openpyxl
import pandas as pd

from lsff_utils.data_prep.extract import gates_foundation, literature

SOURCES_COLUMNS = ["snapshot", "source_file", "source_modified", "sha256"]
"""The columns of sources.csv."""

EXTRACTORS: dict[str, Callable[[pathlib.Path], pd.DataFrame]] = {
    "gates_foundation_long.csv": gates_foundation.extract,
    "literature_long.csv": literature.extract,
}
"""Snapshot file name to the function that extracts it from its workbook."""


def sha256(path: str | pathlib.Path) -> str:
    """The SHA-256 of a file's bytes."""
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def recorded_hashes(sources: str | pathlib.Path) -> dict[str, str]:
    """Snapshot file name to the SHA-256 of the workbook recorded for it in sources.csv."""
    sources = pathlib.Path(sources)
    if not sources.exists():
        return {}
    table = pd.read_csv(sources, dtype=str, keep_default_na=False)
    return dict(zip(table.snapshot, table.sha256))


def new_workbooks(
    workbooks: dict[str, str | pathlib.Path], sources: str | pathlib.Path
) -> dict[str, str | pathlib.Path]:
    """The workbooks that exist and whose SHA-256 differs from the one recorded for their snapshot."""
    recorded = recorded_hashes(sources)
    return {
        snapshot: workbook
        for snapshot, workbook in workbooks.items()
        if pathlib.Path(workbook).exists() and sha256(workbook) != recorded.get(snapshot)
    }


def saved_date(workbook: pathlib.Path) -> datetime.datetime:
    """The date a workbook was last saved, from its properties, or else its modification time."""
    try:
        modified = openpyxl.load_workbook(workbook, read_only=True).properties.modified
    except Exception:
        modified = None
    return modified or datetime.datetime.fromtimestamp(workbook.stat().st_mtime)


def record_source(
    sources: str | pathlib.Path, snapshot: str | pathlib.Path, workbook: str | pathlib.Path
) -> None:
    """Replace the row of sources.csv for a snapshot with the workbook it came from."""
    sources, workbook = pathlib.Path(sources), pathlib.Path(workbook)
    name = pathlib.Path(snapshot).name
    table = (
        pd.read_csv(sources, dtype=str, keep_default_na=False)
        if sources.exists()
        else pd.DataFrame(columns=SOURCES_COLUMNS)
    )
    row = {
        "snapshot": name,
        "source_file": workbook.name,
        "source_modified": saved_date(workbook).strftime("%Y-%m-%d %H:%M"),
        "sha256": sha256(workbook),
    }
    table = pd.concat([table[table.snapshot != name], pd.DataFrame([row])])
    table.sort_values("snapshot")[SOURCES_COLUMNS].to_csv(
        sources, index=False, lineterminator="\n"
    )


def take_snapshots(
    workbooks: dict[str, str | pathlib.Path],
    extracts: str | pathlib.Path,
    sources: str | pathlib.Path,
) -> None:
    """Extract each workbook into its snapshot in extracts, then record it in sources.csv."""
    tables = {
        snapshot: EXTRACTORS[snapshot](pathlib.Path(workbook))
        for snapshot, workbook in workbooks.items()
    }
    for snapshot, df in tables.items():
        df.to_csv(pathlib.Path(extracts) / snapshot, index=False, lineterminator="\n")
        record_source(sources, snapshot, workbooks[snapshot])
