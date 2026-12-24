"""Tests for the HCES and DHS microdata extracts and the record of their survey settings."""

import json
import pathlib
from collections.abc import Mapping

import numpy as np
import pandas as pd
import pytest

from lsff_utils.data_prep.extract import dhs, hces, microdata, utilities

DATA_PREP = pathlib.Path(__file__).parents[1] / "0100_data_prep"
"""The data prep folder, which holds the committed extracts and today's results files."""

SETTINGS = {
    "round": 2016,
    "directory": "/snfs1/FIRST",
    "files": {1: "a.TXT", 2: "b.TXT", 11: "c.TXT"},
}
"""Settings of one survey and location, with a round that is a number, and a nested block
with integer keys, as location.yaml has for HCES."""

OTHER_SETTINGS = {"round": "2023-2024", "directory": "/snfs1/SECOND"}
"""Settings that differ from `SETTINGS` in each value and have no nested block."""


def test_weighted_avg_and_std_skips_nan() -> None:
    result = utilities.weighted_avg_and_std(
        pd.Series([1.0, 3.0, np.nan]), pd.Series([1.0, 3.0, 100.0])
    )
    assert result["mean"] == pytest.approx(2.5)
    assert result["sd"] == pytest.approx(np.sqrt(0.75))


def test_to_long_fills_missing_columns() -> None:
    values = pd.Series(
        [0.1, 0.2],
        index=pd.MultiIndex.from_tuples(
            [("Female", 1), ("Female", 2)], names=["sex", "wealth_quintile"]
        ),
    )
    df = utilities.to_long(values, "some_metric", vehicle="rice")
    assert list(df.columns) == utilities.EXTRACT_COLUMNS
    assert df.location.isna().all() and (df.vehicle == "rice").all()
    assert df.pregnant.isna().all() and df.age_start.isna().all()
    assert df.value.tolist() == [0.1, 0.2]


def test_to_long_gives_only_the_columns_it_is_given() -> None:
    values = pd.Series([0.1], index=pd.Index([1], name="wealth_quintile"))
    df = utilities.to_long(values, "some_metric", "rice", hces.HCES_COLUMNS)
    assert list(df.columns) == hces.HCES_COLUMNS
    assert "pregnant" not in df.columns


def test_to_long_rejects_a_column_it_is_not_given() -> None:
    values = pd.Series([0.1], index=pd.Index(["pregnant"], name="pregnant"))
    with pytest.raises(ValueError, match="pregnant"):
        utilities.to_long(values, "some_metric", columns=hces.HCES_COLUMNS)


def test_to_long_rejects_unknown_columns() -> None:
    values = pd.Series([0.1], index=pd.Index(["x"], name="state"))
    with pytest.raises(ValueError, match="state"):
        utilities.to_long(values, "some_metric")


def test_write_extract_is_stable(tmp_path: pathlib.Path) -> None:
    rows = pd.concat(
        [
            utilities.to_long(
                pd.Series([2.0, 1.0], index=pd.Index([2, 1], name="wealth_quintile")), "b"
            ).assign(location="nigeria"),
            utilities.to_long(
                pd.Series([3.0], index=pd.Index([1], name="wealth_quintile")), "a"
            ).assign(location="india"),
        ]
    )
    first, second = tmp_path / "first.csv", tmp_path / "second.csv"
    microdata._write_extract(rows, first)
    microdata._write_extract(rows.iloc[::-1], second)
    assert first.read_bytes() == second.read_bytes()
    written = pd.read_csv(first)
    assert written.location.tolist() == ["india", "nigeria", "nigeria"]
    assert written.wealth_quintile.tolist() == [1, 1, 2]


def test_write_extract_writes_rows_without_a_pregnant_column(tmp_path: pathlib.Path) -> None:
    """An HCES extract has no `pregnant` column, and is still written in a fixed order."""
    rows = (
        utilities.to_long(
            pd.Series([2.0, 1.0], index=pd.Index([2, 1], name="wealth_quintile")),
            "a",
            "rice",
            hces.HCES_COLUMNS,
        )
    ).assign(location="india")
    path = tmp_path / "hces_long.csv"
    microdata._write_extract(rows, path)
    written = pd.read_csv(path)
    assert "pregnant" not in written.columns
    assert written.wealth_quintile.tolist() == [1, 2]


def test_write_extract_rejects_duplicates(tmp_path: pathlib.Path) -> None:
    values = pd.Series([1.0, 2.0], index=pd.Index([1, 1], name="wealth_quintile"))
    with pytest.raises(ValueError, match="duplicate"):
        microdata._write_extract(utilities.to_long(values, "a"), tmp_path / "x.csv")


def test_needs_extraction_without_a_record(tmp_path: pathlib.Path) -> None:
    """A survey and location with no settings record needs an extraction."""
    assert microdata.needs_extraction("dhs", "nigeria", SETTINGS, tmp_path)


def test_needs_no_extraction_after_extracting(
    tmp_path: pathlib.Path, fake_extractors: None
) -> None:
    """After `extract`, the same settings need no extraction, including a nested block with
    integer keys and a round that is a number. The order of the settings does not matter."""
    microdata.extract("dhs", "nigeria", SETTINGS, tmp_path)
    assert not microdata.needs_extraction("dhs", "nigeria", SETTINGS, tmp_path)
    reordered = dict(reversed(SETTINGS.items()))
    assert not microdata.needs_extraction("dhs", "nigeria", reordered, tmp_path)


@pytest.mark.parametrize(
    "edited",
    [
        pytest.param({**SETTINGS, "women": "W.DTA"}, id="added"),
        pytest.param(
            {name: value for name, value in SETTINGS.items() if name != "directory"},
            id="removed",
        ),
        pytest.param({**SETTINGS, "round": 2019}, id="edited"),
        pytest.param(
            {**SETTINGS, "files": {**SETTINGS["files"], 2: "d.TXT"}}, id="nested_file_edited"
        ),
    ],
)
def test_needs_extraction_after_an_edit(
    tmp_path: pathlib.Path, fake_extractors: None, edited: dict
) -> None:
    """A setting that is added, removed or edited after `extract` needs an extraction. So does
    one edited file of a nested block."""
    microdata.extract("dhs", "nigeria", SETTINGS, tmp_path)
    assert microdata.needs_extraction("dhs", "nigeria", edited, tmp_path)


@pytest.mark.parametrize("survey, location", [("hces", "nigeria"), ("dhs", "india")])
def test_needs_extraction_ignores_other_records(
    tmp_path: pathlib.Path, fake_extractors: None, survey: str, location: str
) -> None:
    """A record of another survey of the location, or of the same survey of another location,
    does not count as the record of this survey and location."""
    microdata.extract(survey, location, SETTINGS, tmp_path)
    assert not microdata.needs_extraction(survey, location, SETTINGS, tmp_path)
    assert microdata.needs_extraction("dhs", "nigeria", SETTINGS, tmp_path)


def test_extract_writes_the_extract_and_its_record(
    tmp_path: pathlib.Path, fake_extractors: None
) -> None:
    """`extract` creates the directory of the location, and writes only
    `nigeria/dhs_long.csv` and `nigeria/dhs_sources.json` in it. Every row of the extract has
    the location. The record holds the settings as JSON."""
    microdata.extract("dhs", "nigeria", SETTINGS, tmp_path)
    assert set(_read_files(tmp_path)) == {"nigeria/dhs_long.csv", "nigeria/dhs_sources.json"}

    rows = pd.read_csv(tmp_path / "nigeria/dhs_long.csv")
    assert list(rows.columns) == utilities.EXTRACT_COLUMNS
    assert rows.location.tolist() == ["nigeria", "nigeria"]
    assert rows.metric.tolist() == ["metric_2016", "metric_2016"]
    assert rows.value.tolist() == [1.0, 2.0]

    record = json.loads((tmp_path / "nigeria/dhs_sources.json").read_text())
    # JSON keys are text
    assert record == {**SETTINGS, "files": {"1": "a.TXT", "2": "b.TXT", "11": "c.TXT"}}


def test_extract_changes_no_other_file(tmp_path: pathlib.Path, fake_extractors: None) -> None:
    """Extracting one survey of one location leaves the bytes of the extracts and records of
    another survey of that location, and of the same survey of another location, as they
    were."""
    microdata.extract("hces", "nigeria", SETTINGS, tmp_path)
    microdata.extract("dhs", "india", SETTINGS, tmp_path)
    before = _read_files(tmp_path)
    assert len(before) == 4

    microdata.extract("dhs", "nigeria", OTHER_SETTINGS, tmp_path)

    after = _read_files(tmp_path)
    assert {path: after.get(path) for path in before} == before


def test_extract_replaces_the_extract_and_its_record(
    tmp_path: pathlib.Path, fake_extractors: None
) -> None:
    """A second `extract` with other settings leaves no rows or settings of the first."""
    microdata.extract("dhs", "nigeria", SETTINGS, tmp_path)
    microdata.extract("dhs", "nigeria", OTHER_SETTINGS, tmp_path)
    rows = pd.read_csv(tmp_path / "nigeria/dhs_long.csv")
    assert rows.metric.tolist() == ["metric_2023-2024", "metric_2023-2024"]
    record = json.loads((tmp_path / "nigeria/dhs_sources.json").read_text())
    assert record == OTHER_SETTINGS


def test_extract_with_an_unknown_survey_writes_nothing(tmp_path: pathlib.Path) -> None:
    """A survey with no extractor raises a ValueError that names it, and no file or directory
    is created."""
    with pytest.raises(ValueError, match="mics"):
        microdata.extract("mics", "nigeria", SETTINGS, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_extract_with_duplicate_rows_writes_nothing(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If the extractor gives duplicate rows, `extract` raises a ValueError and writes neither
    the extract nor the record, so an extraction is still needed."""
    rows = _make_rows(SETTINGS, utilities.EXTRACT_COLUMNS)
    monkeypatch.setattr(dhs, "extract_tables", lambda settings: pd.concat([rows, rows]))
    with pytest.raises(ValueError, match="duplicate"):
        microdata.extract("dhs", "nigeria", SETTINGS, tmp_path)
    assert _read_files(tmp_path) == {}
    assert microdata.needs_extraction("dhs", "nigeria", SETTINGS, tmp_path)


@pytest.fixture
def fake_extractors(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make both extractors return the rows of `_make_rows`, and read no survey files."""
    monkeypatch.setattr(
        dhs,
        "extract_tables",
        lambda settings: _make_rows(settings, utilities.EXTRACT_COLUMNS),
    )
    monkeypatch.setattr(
        hces, "extract_tables", lambda settings: _make_rows(settings, hces.HCES_COLUMNS)
    )


def _make_rows(settings: Mapping, columns: list[str]) -> pd.DataFrame:
    """Two extract rows with no location, whose metric names the round of the settings."""
    values = pd.Series([2.0, 1.0], index=pd.Index([2, 1], name="wealth_quintile"))
    return utilities.to_long(values, f"metric_{settings['round']}", columns=columns)


def _read_files(directory: pathlib.Path) -> dict[str, bytes]:
    """The bytes of each file under a directory, by its path relative to the directory."""
    return {
        path.relative_to(directory).as_posix(): path.read_bytes()
        for path in directory.rglob("*")
        if path.is_file()
    }


def test_wealth_quintile_probabilities_sum_to_one() -> None:
    members = pd.DataFrame(
        {
            "sex": ["Female"] * 4 + ["Male"] * 2,
            "age_start": [15.0] * 6,
            "age_end": [30.0] * 6,
            "pregnant": ["not_pregnant"] * 6,
            "wealth_quintile": [1, 1, 2, 5, 1, 3],
            "weight": [1.0, 1.0, 2.0, 4.0, 1.0, 3.0],
        }
    )
    probabilities = dhs._wealth_quintile_probabilities(members)
    assert probabilities[("Female", 15.0, 30.0, "not_pregnant", 5)] == pytest.approx(0.5)
    assert probabilities[("Male", 15.0, 30.0, "not_pregnant", 3)] == pytest.approx(0.75)


def test_general_fertility_rates() -> None:
    births = pd.DataFrame(
        {
            "interview_date": [1300, 1300, 1300],
            "birth_date": [1290, 1200, 1299],
            "weight": [1.0, 1.0, 2.0],
            "wealth_quintile": [1, 1, 2],
        }
    )
    women = pd.DataFrame(
        {
            "interview_date": [1300, 1300],
            "date_of_birth": [1000, 1000],
            "weight": [1.0, 2.0],
            "wealth_quintile": [1, 2],
        }
    )
    rates = dhs._general_fertility_rates(births, women)
    assert rates[1] == pytest.approx(1 * 1_000 / 3)
    assert rates[2] == pytest.approx(2 * 1_000 / 6)


def test_maternal_disorders_incidence_disparities_index() -> None:
    births = pd.DataFrame(
        {
            "interview_date": [1300],
            "birth_date": [1290],
            "weight": [1.0],
            "wealth_quintile": [1],
        }
    )
    women = pd.DataFrame(
        {
            "interview_date": [1300],
            "date_of_birth": [1000],
            "weight": [1.0],
            "wealth_quintile": [1],
        }
    )
    rates = pd.Series([2.0], index=pd.Index([1], name="wealth_quintile"))
    disparities = dhs._maternal_disorders_incidence_disparities(rates, births, women)
    assert disparities.index.names == ["wealth_quintile", "sex"]
    assert disparities[(1, "Female")] == pytest.approx(2.0 / (1_000 / 3))


def test_one_row_per_repeat() -> None:
    df = pd.DataFrame(
        {
            "v005": [1, 2],
            "mm1_01": ["female", "male"],
            "mm1_02": ["male", np.nan],
            "mm2_01": [1, 2],
            "mm2_02": [3, np.nan],
        }
    )
    rows = dhs._one_row_per_repeat(df, ["v005"], ["mm1", "mm2"])
    assert list(rows.columns) == ["v005", "mm1", "mm2"]
    assert rows[rows.mm1.notna()].shape[0] == 3
    assert set(rows[rows.v005 == 1].mm1) == {"female", "male"}


def test_build_common_id_pads_fields() -> None:
    fields = {column: ["1"] for column in hces.COMMON_ID_COLUMNS}
    common_id = hces._build_common_id(pd.DataFrame(fields))
    assert len(common_id[0]) == sum(hces.COMMON_ID_WIDTHS)
    assert common_id[0].startswith("0001")


def test_weighted_summary_by_group() -> None:
    df = pd.DataFrame(
        {"wealth_quintile": [1, 1, 2], "x": [1.0, 3.0, 5.0], "multiplier": [1, 3, 1]}
    )
    summary = hces._weighted_summary(df, lambda d: d.x, by=["wealth_quintile"])
    assert summary["mean"].tolist() == [2.5, 5.0]
    assert np.allclose(summary["sd"], [np.sqrt(0.75), 0.0])


def _old_table(path: pathlib.Path) -> pd.DataFrame:
    """One of today's committed tables, with its stratum columns as the extract writes them."""
    df = pd.read_csv(path).drop(columns=["vehicle_name"], errors="ignore")
    if "1" in df.columns:
        df = df.melt(
            id_vars=["sex", "age_start", "age_end", "pregnant"],
            var_name="wealth_quintile",
            value_name="value",
        ).dropna(subset=["value"])
    for column in ["age_start", "age_end"]:
        if column in df:
            df[column] = df[column].astype(float)
    df["wealth_quintile"] = df.wealth_quintile.astype(int)
    return df


def _old_tables(survey: str) -> list[tuple[str, str | None, str, pathlib.Path]]:
    """(location, vehicle, metric, path) for each of today's committed tables of a survey."""
    results, hces_dir = DATA_PREP / "results", DATA_PREP / "hces"
    if survey == "dhs":
        tables = []
        for location in ["india", "nigeria", "ethiopia"]:
            tables += [
                (
                    location,
                    None,
                    "hemoglobin_mean_disparities",
                    results / "hemoglobin/mean_disparities",
                ),
                (
                    location,
                    None,
                    "hemoglobin_sd_disparities",
                    results / "hemoglobin/sd_disparities",
                ),
                (
                    location,
                    None,
                    "wealth_quintile_probabilities",
                    results / "wealth_quintile_probabilities",
                ),
                (
                    location,
                    None,
                    "birth_weight_disparities",
                    results / "birth_weight_disparities",
                ),
            ]
        tables += [
            (
                location,
                None,
                "maternal_disorders_incidence_disparities",
                results / "maternal_disorders_incidence_disparities",
            )
            # India's filter on living women was corrected in MIC-7906, so its table changes.
            for location in ["nigeria"]
        ]
        return [(loc, v, m, d / f"{loc}.csv") for loc, v, m, d in tables]
    tables = []
    for vehicle in ["rice", "wheat", "salt"]:
        consumption = results / vehicle / "vehicle_consumption"
        tables += [
            ("india", vehicle, "vehicle_consumption_any", consumption / "any/india.csv"),
            (
                "india",
                vehicle,
                "vehicle_consumption_amount_mean",
                consumption / "amount/mean/india.csv",
            ),
            (
                "india",
                vehicle,
                "vehicle_consumption_amount_sd",
                consumption / "amount/sd/india.csv",
            ),
        ]
    for vehicle in ["wheat", "salt"]:
        tables.append(
            (
                "india",
                vehicle,
                "proportion_purchased",
                hces_dir / f"india_{vehicle}_proportion_purchased.csv",
            )
        )
    partial = results / "iron/rice/baseline_fortification/partial_coverage_amount"
    tables += [
        ("india", "rice", "partial_coverage_amount_mean", partial / "mean/india.csv"),
        ("india", "rice", "partial_coverage_amount_sd", partial / "sd/india.csv"),
    ]
    for metric in [
        "share_eating_any_government_rice",
        "share_eating_only_government_rice",
        "proportion_government_rice",
        "non_government_rice_proportion_purchased",
    ]:
        name = (
            "india_non_government_rice_proportion_purchased.csv"
            if metric.startswith("non")
            else f"india_{metric}.csv"
        )
        tables.append(("india", "rice", metric, hces_dir / name))
    return tables


@pytest.mark.parametrize("survey", ["dhs", "hces"])
def test_extract_matches_old_tables(survey: str) -> None:
    extract_paths = (DATA_PREP / "extracts").glob(f"*/{survey}_long.csv")
    extract = pd.concat([pd.read_csv(path) for path in extract_paths])
    for location, vehicle, metric, path in _old_tables(survey):
        old = _old_table(path)
        rows = extract[(extract.location == location) & (extract.metric == metric)]
        if vehicle is not None:
            rows = rows[rows.vehicle == vehicle]
        dimensions = [c for c in old.columns if c != "value"]
        assert (
            rows[
                [
                    c
                    for c in utilities.KEY_COLUMNS[3:]
                    if c not in dimensions and c in rows.columns
                ]
            ]
            .isna()
            .all()
            .all()
        ), metric
        merged = old.merge(
            rows[dimensions + ["value"]],
            on=dimensions,
            how="outer",
            suffixes=("_old", "_new"),
        )
        assert len(merged) == len(old) == len(rows), (location, vehicle, metric)
        np.testing.assert_allclose(
            merged.value_new,
            merged.value_old,
            rtol=1e-12,
            err_msg=str((location, vehicle, metric)),
        )
