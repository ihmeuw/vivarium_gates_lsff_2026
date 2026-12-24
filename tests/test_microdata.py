"""Tests for the HCES and DHS microdata extracts and the record of their survey settings."""

import pathlib

import numpy as np
import pandas as pd
import pytest

from lsff_utils.data_prep.extract import dhs, hces, microdata, utilities

SETTINGS = {
    "india": {
        "round": "2015-2016",
        "directory": "/snfs1/IND",
        "files": {1: "a.TXT", 2: "b.TXT"},
    },
    "nigeria": {"round": "2023-2024", "directory": "/snfs1/NGA"},
}
"""Survey settings with a nested block and integer keys, as location.yaml has for HCES."""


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


def test_flatten_settings_joins_nested_keys() -> None:
    table = microdata._flatten_settings("hces", SETTINGS)
    assert list(table.columns) == microdata.RECORD_COLUMNS
    india = table[table.location == "india"].set_index("setting").value
    assert india["round"] == "2015-2016"
    assert india["files.1"] == "a.TXT"


def test_settings_changed_without_record(tmp_path: pathlib.Path) -> None:
    assert microdata.settings_changed("dhs", SETTINGS, tmp_path / "microdata_sources.csv")


def test_settings_unchanged_after_recording(tmp_path: pathlib.Path) -> None:
    record = tmp_path / "microdata_sources.csv"
    microdata._record_settings(record, "dhs", SETTINGS)
    assert not microdata.settings_changed("dhs", SETTINGS, record)


@pytest.mark.parametrize(
    "change",
    [
        lambda s: s["nigeria"].update(round="2018"),
        lambda s: s["india"]["files"].update({1: "new.TXT"}),
        lambda s: s.pop("nigeria"),
        lambda s: s.update(ethiopia={"round": "2016"}),
    ],
)
def test_settings_changed_after_edit(tmp_path: pathlib.Path, change) -> None:
    record = tmp_path / "microdata_sources.csv"
    microdata._record_settings(record, "dhs", SETTINGS)
    edited = {
        location: {**s, "files": dict(s.get("files", {}))} for location, s in SETTINGS.items()
    }
    change(edited)
    assert microdata.settings_changed("dhs", edited, record)


def test_record_keeps_other_surveys(tmp_path: pathlib.Path) -> None:
    record = tmp_path / "microdata_sources.csv"
    microdata._record_settings(record, "dhs", SETTINGS)
    microdata._record_settings(record, "hces", {"india": {"round": "2023-2024"}})
    assert not microdata.settings_changed("dhs", SETTINGS, record)
    assert not microdata.settings_changed("hces", {"india": {"round": "2023-2024"}}, record)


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
