"""Tests for extracting the Gates Foundation workbook into its snapshot."""

import pathlib
from collections.abc import Iterator

import openpyxl
import pandas as pd
import pytest
from loguru import logger

from lsff_utils.data_prep import layout
from lsff_utils.data_prep.extract import gates_foundation, snapshot


def write_gf_workbook(path: pathlib.Path, compliance: float = 0.9) -> pathlib.Path:
    """A small GF background data workbook with one cell of each kind the extractor handles."""
    wb = openpyxl.Workbook()
    matrix = wb.active
    matrix.title = "Burden x Vehicle Matrix"
    matrix.append([None, None, "Wheat flour", None, "Burden"])
    matrix.append(["Country", "Tier", "Cons", "Cov", "Iron"])
    matrix.append(["Nigeria", "Core", 0.5, "=C3*2", 1000])
    matrix.append(["Total", None, 9, None, None])

    stratified = wb.create_sheet("Nigeria (stratified)")
    stratified.append([None, "Wheat"])
    stratified.append(["Stratum", "Cov"])
    stratified.append(["National", "='Burden x Vehicle Matrix'!D3"])
    stratified.append(["Wealth quintile", None])
    stratified.append(["Poorest", 0.2])
    stratified.append(["Richest", "40% (2022)"])

    over_time = wb.create_sheet("Coverage Over Time")
    over_time.append(["Country", "Vehicle", "2035 Compliance", "2035 Effective coverage"])
    over_time.append(["Nigeria", "Wheat", compliance, 0.3])
    wb.save(path)
    return path


@pytest.fixture
def paths(tmp_path: pathlib.Path) -> dict:
    """The fixture workbook, and the extracts folder and sources.csv its snapshot goes to."""
    workbook_dir = tmp_path / "workbooks"
    extracts = tmp_path / "extracts"
    workbook_dir.mkdir()
    extracts.mkdir()
    return {
        "workbook": write_gf_workbook(workbook_dir / "Nutrition PST Background Data.xlsx"),
        "extracts": extracts,
        "sources": extracts / "sources.csv",
    }


def test_gf_extract_rows(paths: dict) -> None:
    df = gates_foundation.extract(paths["workbook"])
    columns = [
        "source_sheet",
        "source_cell",
        "vehicle",
        "stratum_type",
        "stratum",
        "metric",
        "year",
        "value",
    ]
    expected = pd.DataFrame(
        [
            [
                "Burden x Vehicle Matrix",
                "C3",
                "Wheat",
                "national",
                "National",
                "consolidation",
                "current",
                0.5,
            ],
            [
                "Burden x Vehicle Matrix",
                "E3",
                None,
                "national",
                "National",
                "burden:iron",
                "current",
                1000,
            ],
            [
                "Nigeria (stratified)",
                "B5",
                "Wheat",
                "wealth_quintile",
                "Lowest",
                "coverage",
                "current",
                0.2,
            ],
            [
                "Nigeria (stratified)",
                "B6",
                "Wheat",
                "wealth_quintile",
                "Highest",
                "coverage",
                "current",
                None,
            ],
            [
                "Coverage Over Time",
                "C2",
                "Wheat",
                "national",
                "National",
                "compliance",
                "2035",
                0.9,
            ],
        ],
        columns=columns,
    )
    pd.testing.assert_frame_equal(df[columns], expected, check_dtype=False)
    assert df.loc[3, "raw"] == "40% (2022)"


def test_snapshot_rows(paths: dict) -> None:
    df = gates_foundation.to_snapshot(gates_foundation.extract(paths["workbook"]))
    assert list(df.columns) == gates_foundation.SNAPSHOT_COLUMNS
    columns = ["location", "vehicle", "metric", "year", "wealth_quintile", "value", "raw"]
    expected = pd.DataFrame(
        [
            ["nigeria", "wheat", "consolidation", "current", "total", 0.5, 0.5],
            ["nigeria", None, "burden:iron", "current", "total", 1000, 1000],
            ["nigeria", "wheat", "coverage", "current", "1", 0.2, 0.2],
            ["nigeria", "wheat", "coverage", "current", "5", None, "40% (2022)"],
            ["nigeria", "wheat", "compliance", "2035", "total", 0.9, 0.9],
        ],
        columns=columns,
    )
    pd.testing.assert_frame_equal(df[columns], expected, check_dtype=False)


def _extracted(rows: list[tuple]) -> pd.DataFrame:
    """Rows of an extract from (stratum_type, stratum, value) tuples for Nigeria wheat coverage."""
    return pd.DataFrame(
        [
            dict(
                source_sheet="sheet",
                source_cell=f"A{i}",
                country="Nigeria",
                vehicle="Wheat",
                stratum_type=stratum_type,
                stratum=stratum,
                metric="coverage",
                year="current",
                value=value,
                raw=value,
            )
            for i, (stratum_type, stratum, value) in enumerate(rows)
        ]
    )


QUINTILE_LABELS = ["Lowest", "Second", "Middle", "Fourth", "Highest"]
"""The wealth quintile labels of an extract, in order."""


def test_snapshot_leaves_out_other_strata() -> None:
    df = gates_foundation.to_snapshot(
        _extracted(
            [
                ("national", "National", 0.5),
                ("zone", "North East", 0.4),
                ("residence", "Urban", 0.6),
                ("wealth_quintile", "Lowest", 0.3),
            ]
        )
    )
    assert list(df.wealth_quintile) == ["total", "1"]


def test_snapshot_rejects_unknown_quintile_label() -> None:
    with pytest.raises(ValueError, match="no snapshot quintile"):
        gates_foundation.to_snapshot(
            _extracted([("wealth_quintile", gates_foundation.ALL_SAME, 0.3)])
        )


def _series(total: float | None, quintiles: list[float | None]) -> pd.DataFrame:
    """A snapshot of one series with a national total and the given quintile values."""
    rows = [("national", "National", total)] + [
        ("wealth_quintile", label, value) for label, value in zip(QUINTILE_LABELS, quintiles)
    ]
    return gates_foundation.to_snapshot(_extracted(rows))


@pytest.fixture
def warnings() -> Iterator[list[str]]:
    """The warnings that loguru logs during the test."""
    messages: list[str] = []
    handler = logger.add(messages.append, level="WARNING", format="{message}")
    yield messages
    logger.remove(handler)


def test_to_snapshot_passes_totals_within_tolerance(warnings: list[str]) -> None:
    _series(0.55, [0.4, 0.5, 0.5, 0.6, 0.7])
    assert warnings == []


def test_to_snapshot_warns_about_totals_outside_tolerance(warnings: list[str]) -> None:
    _series(0.9, [0.4, 0.5, 0.5, 0.6, 0.7])
    assert len(warnings) == 1
    assert "nigeria wheat coverage current: quintile mean 0.54, total 0.9" in warnings[0]


@pytest.mark.parametrize(
    "total, quintiles",
    [
        (None, [0.1, 0.1, 0.1, 0.1, 0.1]),
        (0.9, [0.1, 0.1, 0.1, 0.1, None]),
        (0.9, [0.1, 0.1, 0.1]),
    ],
    ids=["no total value", "missing quintile value", "missing quintile row"],
)
def test_to_snapshot_skips_totals_check_without_both(
    total: float | None, quintiles: list[float | None], warnings: list[str]
) -> None:
    _series(total, quintiles)
    assert warnings == []


def test_snapshot_matches_extract(paths: dict) -> None:
    snapshot.snapshot_gates_foundation(paths["workbook"], paths["extracts"], paths["sources"])
    expected = gates_foundation.to_snapshot(
        gates_foundation.extract(paths["workbook"])
    ).to_csv(index=False, lineterminator="\n")
    assert (paths["extracts"] / layout.GATES_FOUNDATION_EXTRACT_FILE).read_text() == expected
    sources = pd.read_csv(paths["sources"], dtype=str)
    assert list(sources.columns) == snapshot.SOURCES_COLUMNS
    assert dict(zip(sources.snapshot, sources.sha256)) == {
        layout.GATES_FOUNDATION_EXTRACT_FILE: snapshot.sha256(paths["workbook"])
    }


def test_snapshotting_twice_gives_identical_bytes(paths: dict) -> None:
    snapshot.snapshot_gates_foundation(paths["workbook"], paths["extracts"], paths["sources"])
    outputs = [paths["extracts"] / layout.GATES_FOUNDATION_EXTRACT_FILE, paths["sources"]]
    before = {p: p.read_bytes() for p in outputs}
    snapshot.snapshot_gates_foundation(paths["workbook"], paths["extracts"], paths["sources"])
    assert {p: p.read_bytes() for p in outputs} == before


def test_workbook_with_no_sources_is_new(paths: dict) -> None:
    assert snapshot.gates_foundation_is_new(paths["workbook"], paths["sources"])


def test_workbook_is_not_new_after_snapshotting(paths: dict) -> None:
    snapshot.snapshot_gates_foundation(paths["workbook"], paths["extracts"], paths["sources"])
    assert not snapshot.gates_foundation_is_new(paths["workbook"], paths["sources"])


def test_changed_workbook_is_new(paths: dict) -> None:
    snapshot.snapshot_gates_foundation(paths["workbook"], paths["extracts"], paths["sources"])
    write_gf_workbook(paths["workbook"], compliance=0.8)
    assert snapshot.gates_foundation_is_new(paths["workbook"], paths["sources"])


def test_missing_workbook_is_not_new(paths: dict) -> None:
    paths["workbook"].unlink()
    assert not snapshot.gates_foundation_is_new(paths["workbook"], paths["sources"])


def test_record_source_replaces_old_columns(tmp_path: pathlib.Path, paths: dict) -> None:
    sources = tmp_path / "sources.csv"
    sources.write_text(
        "snapshot,source_file,source_modified,sha256,extracted_on\n"
        "gates_foundation_long.csv,old.xlsx,2026-01-01 00:00,abc,2026-01-02\n"
    )
    snapshot.record_source(sources, "gates_foundation_long.csv", paths["workbook"])
    header, row = sources.read_text().splitlines()
    assert header == ",".join(snapshot.SOURCES_COLUMNS)
    assert row.startswith("gates_foundation_long.csv,Nutrition PST Background Data.xlsx,")
