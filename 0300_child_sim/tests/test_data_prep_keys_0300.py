"""Tests of the artifact keys that come from data prep. No test pulls from GBD."""

from pathlib import Path

import pandas as pd
import pytest

# The loader needs the `[data]` extra
pytest.importorskip("vivarium.inputs")

from lsff_utils import config_utils, paths  # noqa: E402
from lsff_utils.data_prep import arms  # noqa: E402
from vivarium_gates_lsff_2026_child.constants import data_keys  # noqa: E402
from vivarium_gates_lsff_2026_child.data import loader  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]


def _clear_cache():
    """Empty the cache of `get_data`, if it has one."""
    if hasattr(loader.get_data, "cache_clear"):
        loader.get_data.cache_clear()


@pytest.fixture(autouse=True)
def checkout(monkeypatch):
    """Use the arm list and the results of this checkout, with an empty cache.

    The paths come from the location of this file, because the installed module can be
    outside the repository, as in CI.
    """
    monkeypatch.setattr(config_utils, "CONFIG_DIR", REPO_ROOT / "0050_config")
    monkeypatch.setattr(paths, "REPO_ROOT", REPO_ROOT)
    _clear_cache()
    yield
    _clear_cache()


@pytest.mark.parametrize("location", ["Ethiopia", "India", "Nigeria"])
def test_birth_weight_disparities_have_five_quintiles(location):
    """For each location with data, the table has the index `wealth_quintile` from 1 to 5 and
    one `value` column, with the values of the data need."""
    data = loader.get_data(data_keys.LBWSG.BIRTH_WEIGHT_WEALTH_DISPARITIES, location, True)
    assert list(data.index.names) == ["wealth_quintile"]
    assert sorted(data.index) == [1, 2, 3, 4, 5]
    assert list(data.columns) == ["value"]

    results_dir = REPO_ROOT / "0100_data_prep" / "results"
    committed = pd.read_csv(
        results_dir / "birth_weight_disparities" / f"{location.lower()}.csv"
    )
    expected = dict(zip(committed["wealth_quintile"], committed["value"]))
    assert data["value"].to_dict() == pytest.approx(expected)


def test_birth_weight_effect_can_be_looked_up_by_vehicle(tmp_path, monkeypatch):
    """`vehicle_name` in the index has every vehicle of the arm list, each with the value of
    `bw_effect`."""
    results_dir = tmp_path / "0100_data_prep" / "results"
    results_dir.mkdir(parents=True)
    (results_dir / "bw_effect.csv").write_text("value\n1.5\n")
    monkeypatch.setattr(paths, "REPO_ROOT", tmp_path)

    key = data_keys.IRON_FORTIFICATION.BIRTH_WEIGHT_EFFECT_SIZE
    data = loader.get_data(key, "India", True, vehicle="rice")
    assert list(data.index.names) == ["vehicle_name"]
    assert list(data.columns) == ["value"]
    assert data.index.is_unique
    vehicles = {arm.vehicle for arm in arms.get_configured_arms()}
    assert vehicles
    assert data["value"].to_dict() == dict.fromkeys(vehicles, 1.5)
