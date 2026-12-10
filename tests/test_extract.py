"""Tests for extracting the GF and literature workbooks into snapshots."""

import pathlib

import openpyxl
import pandas as pd
import pytest

from lsff_utils.data_prep.extract import gates_foundation, literature, snapshot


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


def write_lit_workbook(path: pathlib.Path) -> pathlib.Path:
    """A small literature workbook with an ok row, a misspelt country and an unknown data need."""
    wb = openpyxl.Workbook()
    sheet = wb.active
    sheet.title = "Extraction"
    sheet.append(
        [
            "Country",
            "Vehicle",
            "Fortificant",
            "Population",
            "Data need",
            "Data point name",
            "Units",
            "Value",
            "Data source",
        ]
    )
    sheet.append(
        [
            "Nigeria",
            "Wheat flour",
            None,
            "Non-pregnant WRA",
            "Vehicle consumption by WRA -- any",
            "percentage",
            "%",
            28.2,
            "NFCMS",
        ]
    )
    sheet.append(
        [
            "Nigera",
            "Rice",
            "Iron",
            "WRA",
            "Vehicle fortification at baseline -- any",
            "percentage",
            "%",
            10,
            "Survey",
        ]
    )
    sheet.append(
        ["Nigeria", "Wheat", None, "WRA", "Something else", "mean", "g/day", 5, "Other"]
    )
    ignored = wb.create_sheet("Sheet1")
    ignored.append(["Value", "Data need"])
    ignored.append([1, "any"])
    wb.save(path)
    return path


@pytest.fixture
def paths(tmp_path: pathlib.Path) -> dict:
    """Both fixture workbooks by snapshot name, and the extracts folder and sources.csv they go to."""
    workbook_dir = tmp_path / "workbooks"
    extracts = tmp_path / "extracts"
    workbook_dir.mkdir()
    extracts.mkdir()
    return {
        "workbooks": {
            "gates_foundation_long.csv": write_gf_workbook(
                workbook_dir / "Nutrition PST Background Data.xlsx"
            ),
            "literature_long.csv": write_lit_workbook(
                workbook_dir / "LSFF_model_inputs.xlsx"
            ),
        },
        "extracts": extracts,
        "sources": extracts / "sources.csv",
    }


def test_gf_extract_rows(paths: dict) -> None:
    df = gates_foundation.extract(paths["workbooks"]["gates_foundation_long.csv"])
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


def test_lit_extract_rows(paths: dict) -> None:
    df = literature.extract(paths["workbooks"]["literature_long.csv"])
    assert list(df.source_sheet.unique()) == ["Extraction"]
    assert list(df.country) == ["Nigeria", "Nigeria", "Nigeria"]
    assert list(df.status) == ["ok", "ok", "no_target"]
    assert list(df.need[:2]) == ["any", "baseline_any"]
    assert list(df.value) == [0.282, 0.1, 5.0]
    assert df.lit_id.str.startswith("lit:").all() and df.lit_id.is_unique


def test_lit_extract_rejects_duplicate_ids(tmp_path: pathlib.Path) -> None:
    wb = openpyxl.Workbook()
    wb.active.append(["ID", "Value", "Data need"])
    wb.active.append(["a", 1, "any"])
    wb.active.append(["a", 2, "any"])
    wb.save(tmp_path / "lit.xlsx")
    with pytest.raises(ValueError, match="Duplicate IDs"):
        literature.extract(tmp_path / "lit.xlsx")


def test_snapshots_match_extracts(paths: dict) -> None:
    snapshot.take_snapshots(paths["workbooks"], paths["extracts"], paths["sources"])
    for name, module in [
        ("gates_foundation_long.csv", gates_foundation),
        ("literature_long.csv", literature),
    ]:
        expected = module.extract(paths["workbooks"][name]).to_csv(
            index=False, lineterminator="\n"
        )
        assert (paths["extracts"] / name).read_text() == expected
    sources = pd.read_csv(paths["sources"], dtype=str)
    assert list(sources.columns) == snapshot.SOURCES_COLUMNS
    assert dict(zip(sources.snapshot, sources.sha256)) == {
        name: snapshot.sha256(workbook) for name, workbook in paths["workbooks"].items()
    }


def test_snapshotting_twice_gives_identical_bytes(paths: dict) -> None:
    snapshot.take_snapshots(paths["workbooks"], paths["extracts"], paths["sources"])
    outputs = [
        paths["extracts"] / "gates_foundation_long.csv",
        paths["extracts"] / "literature_long.csv",
        paths["sources"],
    ]
    before = {p: p.read_bytes() for p in outputs}
    snapshot.take_snapshots(paths["workbooks"], paths["extracts"], paths["sources"])
    assert {p: p.read_bytes() for p in outputs} == before


def test_snapshotting_one_workbook_keeps_the_other_row(paths: dict) -> None:
    snapshot.take_snapshots(paths["workbooks"], paths["extracts"], paths["sources"])
    lit_row = (
        pd.read_csv(paths["sources"], dtype=str)
        .set_index("snapshot")
        .loc["literature_long.csv"]
    )
    write_gf_workbook(paths["workbooks"]["gates_foundation_long.csv"], compliance=0.8)
    snapshot.take_snapshots(
        {"gates_foundation_long.csv": paths["workbooks"]["gates_foundation_long.csv"]},
        paths["extracts"],
        paths["sources"],
    )
    sources = pd.read_csv(paths["sources"], dtype=str).set_index("snapshot")
    assert sources.loc["gates_foundation_long.csv", "sha256"] == snapshot.sha256(
        paths["workbooks"]["gates_foundation_long.csv"]
    )
    pd.testing.assert_series_equal(sources.loc["literature_long.csv"], lit_row)


def test_new_workbooks_with_no_sources_is_every_workbook_present(paths: dict) -> None:
    assert snapshot.new_workbooks(paths["workbooks"], paths["sources"]) == paths["workbooks"]


def test_new_workbooks_is_empty_after_snapshotting(paths: dict) -> None:
    snapshot.take_snapshots(paths["workbooks"], paths["extracts"], paths["sources"])
    assert snapshot.new_workbooks(paths["workbooks"], paths["sources"]) == {}


def test_new_workbooks_finds_a_changed_workbook(paths: dict) -> None:
    snapshot.take_snapshots(paths["workbooks"], paths["extracts"], paths["sources"])
    write_gf_workbook(paths["workbooks"]["gates_foundation_long.csv"], compliance=0.8)
    assert snapshot.new_workbooks(paths["workbooks"], paths["sources"]) == {
        "gates_foundation_long.csv": paths["workbooks"]["gates_foundation_long.csv"]
    }


def test_new_workbooks_skips_a_missing_workbook(paths: dict) -> None:
    paths["workbooks"]["literature_long.csv"].unlink()
    assert snapshot.new_workbooks(paths["workbooks"], paths["sources"]) == {
        "gates_foundation_long.csv": paths["workbooks"]["gates_foundation_long.csv"]
    }


def test_record_source_replaces_old_columns(tmp_path: pathlib.Path, paths: dict) -> None:
    sources = tmp_path / "sources.csv"
    sources.write_text(
        "snapshot,source_file,source_modified,sha256,extracted_on\n"
        "gates_foundation_long.csv,old.xlsx,2026-01-01 00:00,abc,2026-01-02\n"
    )
    snapshot.record_source(
        sources, "gates_foundation_long.csv", paths["workbooks"]["gates_foundation_long.csv"]
    )
    header, row = sources.read_text().splitlines()
    assert header == ",".join(snapshot.SOURCES_COLUMNS)
    assert row.startswith("gates_foundation_long.csv,Nutrition PST Background Data.xlsx,")
