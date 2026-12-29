"""Tests of the artifact keys that come from data prep. No test pulls from GBD."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

# The loader needs the `[data]` extra
pytest.importorskip("vivarium.inputs")

from vivarium.artifact import Artifact  # noqa: E402
from vivarium.engine import Component  # noqa: E402
from vivarium.engine.framework.engine import Simulation  # noqa: E402

from lsff_utils import config_utils, paths  # noqa: E402
from lsff_utils.data_prep import arms  # noqa: E402
from lsff_utils.models import population  # noqa: E402
from vivarium_gates_lsff_2026_maternal.components.intervention import (  # noqa: E402
    VehicleConsumption,
)
from vivarium_gates_lsff_2026_maternal.constants import data_keys, metadata  # noqa: E402
from vivarium_gates_lsff_2026_maternal.data import loader  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
QUINTILE_LEVELS = ["1", "2", "3", "4", "5"]


@pytest.fixture(autouse=True)
def checkout(monkeypatch):
    """Use the arm list and the results of this checkout, with an empty cache.

    The paths come from the location of this file, because the installed module can be
    outside the repository, as in CI.
    """
    monkeypatch.setattr(config_utils, "CONFIG_DIR", REPO_ROOT / "0050_config")
    monkeypatch.setattr(
        paths, "DATA_PREP_RESULTS_ROOT", REPO_ROOT / "0100_data_prep" / "results"
    )
    loader.get_data.cache_clear()
    yield
    loader.get_data.cache_clear()


@pytest.fixture
def write_result(tmp_path, monkeypatch):
    """A function that writes a CSV to a results directory that the loader then uses."""
    monkeypatch.setattr(paths, "DATA_PREP_RESULTS_ROOT", tmp_path)

    def write(path, *lines):
        full_path = tmp_path / path
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text("\n".join(lines) + "\n")

    return write


def _get_iron_arms(location=None):
    """The active arms with iron, in every location or in one."""
    iron_arms = [
        arm
        for arm in arms.get_configured_arms()
        if arm.is_active()
        and "iron" in arm.fortificants
        and (location is None or arm.location == location)
    ]
    assert iron_arms
    return iron_arms


def _load(key, arm):
    """The data of an artifact key for an arm."""
    return loader.get_data(key, arm.location.title(), True, vehicle=arm.vehicle)


def test_every_vehicle_key_loads_for_every_iron_arm():
    """For each iron arm of the real arm list and each key in `DATA_NEED_NAMES`, `get_data`
    gives one finite `value` column, five quintiles and the `vehicle_name` of the arm."""
    for arm in _get_iron_arms():
        for key in loader.DATA_NEED_NAMES:
            where = f"{key} of {arm.file}"
            data = _load(key, arm)
            assert list(data.columns) == ["value"], where
            assert np.isfinite(data["value"]).all(), where
            assert data.index.is_unique, where

            index = data.index.to_frame(index=False)
            assert set(index["vehicle_name"]) == {arm.vehicle}, where
            others = [name for name in index.columns if name != "wealth_quintile"]
            for _, group in index.groupby(others):
                assert sorted(group["wealth_quintile"]) == [1, 2, 3, 4, 5], where


@pytest.mark.parametrize(
    "key",
    [
        data_keys.VEHICLE_CONSUMPTION.MEAN,
        data_keys.VEHICLE_CONSUMPTION.STANDARD_DEVIATION,
    ],
)
def test_consumption_keys_have_the_index_that_the_component_needs(key):
    """The mean and SD of consumption have `sex`, `age_start`, `age_end` and
    `wealth_quintile` in the index, for females only."""
    for arm in _get_iron_arms():
        data = _load(key, arm)
        assert {"sex", "age_start", "age_end", "wealth_quintile"} <= set(
            data.index.names
        ), arm.file
        assert set(data.index.get_level_values("sex")) == {"Female"}, arm.file


class _WomenByQuintile(Component):
    """Give each simulant an age, a sex and a wealth quintile, and read the consumption share
    that `VehicleConsumption` gives it."""

    def setup(self, builder):
        builder.population.register_initializer(
            self.on_initialize_simulants, columns=["age", "sex", "wealth_quintile"]
        )

    def on_initialize_simulants(self, pop_data):
        numbers = np.arange(len(pop_data.index))
        self.women = pd.DataFrame(
            {"age": 15.0 + numbers % 35, "sex": "Female", "wealth_quintile": numbers % 5 + 1},
            index=pop_data.index,
        )
        self.population_view.initialize(self.women)

    def get_share(self):
        return self.population_view.get(
            self.women.index, "vehicle_consumption.any_consumed"
        ).squeeze()


def test_the_component_gives_each_quintile_its_consumption_share(tmp_path):
    """For each iron arm, `VehicleConsumption` runs with an artifact that has the consumption
    keys, and gives each woman the share of her age and wealth quintile."""
    for arm in _get_iron_arms():
        artifact_path = tmp_path / f"{arm.location}_{arm.vehicle}.hdf"
        artifact = Artifact(artifact_path)
        artifact.write(data_keys.VEHICLE.NAME, arm.vehicle)
        for key in (
            data_keys.VEHICLE_CONSUMPTION.ANY_CONSUMED,
            data_keys.VEHICLE_CONSUMPTION.MEAN,
            data_keys.VEHICLE_CONSUMPTION.STANDARD_DEVIATION,
        ):
            artifact.write(key, _load(key, arm))

        women = _WomenByQuintile()
        simulation = Simulation(
            components=[women, VehicleConsumption()],
            configuration={
                "input_data": {"artifact_path": str(artifact_path), "input_draw_number": 0},
                "population": {"population_size": 350},
            },
        )
        simulation.setup()
        simulation.initialize_simulants()
        found = women.get_share()

        table = _load(data_keys.VEHICLE_CONSUMPTION.ANY_CONSUMED, arm).reset_index()
        for simulant, woman in women.women.iterrows():
            rows = table[table["wealth_quintile"] == woman["wealth_quintile"]]
            if "age_start" in table.columns:
                rows = rows[
                    (rows["age_start"] <= woman["age"]) & (woman["age"] < rows["age_end"])
                ]
            assert found.loc[simulant] == pytest.approx(rows["value"].item()), arm.file


def test_nigeria_consumption_covers_children_under_5():
    """The mean consumption of a Nigeria arm has rows for ages 0 to 5 and for older ages."""
    for arm in _get_iron_arms("nigeria"):
        index = _load(data_keys.VEHICLE_CONSUMPTION.MEAN, arm).index.to_frame(index=False)
        ages = set(index[["age_start", "age_end"]].itertuples(index=False, name=None))
        assert (0.0, 5.0) in ages, arm.file
        assert any(age_start >= 5 for age_start, _ in ages), arm.file


def test_hemoglobin_effect_size_can_be_looked_up_by_vehicle(write_result):
    """`vehicle_name` is in the index, and the value is the one of the vehicle's data need."""
    write_result("rice_hb_effect.csv", "value", "3.5")
    write_result("salt_hb_effect.csv", "value", "4.5")
    key = data_keys.IRON_FORTIFICATION.HEMOGLOBIN_EFFECT_SIZE
    for vehicle, effect in (("rice", 3.5), ("salt", 4.5)):
        data = loader.get_data(key, "India", True, vehicle=vehicle)
        assert list(data.index.names) == ["vehicle_name"]
        assert list(data.columns) == ["value"]
        assert data["value"].to_dict() == {vehicle: effect}


def test_wealth_quintile_probabilities_combine_the_two_groups(write_result):
    """Pregnant rows are used for their ages, not-pregnant rows only for ages 5 to 15 and 50
    and over, females only, and the five probabilities of each row sum to 1."""
    even = [0.2, 0.2, 0.2, 0.2, 0.2]
    pregnant = {
        ("female", 15, 30): [0.3, 0.25, 0.2, 0.15, 0.1],
        ("female", 30, 50): [0.1, 0.15, 0.2, 0.25, 0.3],
    }
    not_pregnant = {
        ("female", 0, 5): even,
        ("female", 5, 15): [0.4, 0.3, 0.1, 0.1, 0.1],
        ("female", 15, 30): even,
        ("female", 30, 50): even,
        ("female", 50, 125): [0.1, 0.1, 0.1, 0.3, 0.4],
        ("male", 5, 15): even,
        ("male", 50, 125): even,
    }
    for name, groups in (("pregnant", pregnant), ("not_pregnant", not_pregnant)):
        write_result(
            f"wealth_quintile_probabilities_{name}/india.csv",
            "sex,age_start,age_end,wealth_quintile,value",
            *[
                f"{sex},{age_start},{age_end},{quintile},{value}"
                for (sex, age_start, age_end), values in groups.items()
                for quintile, value in enumerate(values, 1)
            ],
        )

    key = data_keys.POPULATION.WEALTH_QUINTILE_PROBABILITIES
    data = loader.get_data(key, "India", True)
    assert list(data.columns) == []
    assert set(data.index.names) == {"sex", "age_start", "age_end", *QUINTILE_LEVELS}
    index = data.index.to_frame(index=False)
    assert set(index["sex"]) == {"Female"}
    assert index[QUINTILE_LEVELS].sum(axis=1).tolist() == pytest.approx([1.0] * len(index))
    rows = index.sort_values("age_start")
    ages = list(rows[["age_start", "age_end"]].itertuples(index=False, name=None))
    assert ages == [(5.0, 15.0), (15.0, 30.0), (30.0, 50.0), (50.0, 125.0)]
    probabilities = rows[QUINTILE_LEVELS].to_numpy(dtype=float)
    assert probabilities == pytest.approx(
        np.array(
            [
                [0.4, 0.3, 0.1, 0.1, 0.1],
                [0.3, 0.25, 0.2, 0.15, 0.1],
                [0.1, 0.15, 0.2, 0.25, 0.3],
                [0.1, 0.1, 0.1, 0.3, 0.4],
            ]
        )
    )


def test_population_structure_is_population_times_pregnancy_end_rate(monkeypatch):
    """With `models.population` mocked, each value is the population times the pregnancy
    end incidence, and the years are `GBD_EXTRACT_YEAR` and the next year."""
    index = pd.MultiIndex.from_tuples(
        [("Female", 20.0, 25.0), ("Female", 25.0, 30.0), ("Male", 20.0, 25.0)],
        names=["sex", "age_start", "age_end"],
    )

    def get_total_population(location):
        assert location.lower() == "india"
        return pd.Series([1000.0, 800.0, 500.0], index=index, name="value")

    def get_pregnancy_end_incidence(location):
        assert location.lower() == "india"
        return pd.Series([0.15, 0.25, 0.0], index=index, name="value")

    monkeypatch.setattr(population, "get_total_population", get_total_population)
    monkeypatch.setattr(
        population, "get_pregnancy_end_incidence", get_pregnancy_end_incidence
    )

    data = loader.get_data(data_keys.POPULATION.STRUCTURE, "India", True)
    assert list(data.columns) == ["value"]
    table = data.reset_index()
    assert set(table["year_start"]) == {metadata.GBD_EXTRACT_YEAR}
    assert set(table["year_end"]) == {metadata.GBD_EXTRACT_YEAR + 1}
    assert len(table) == 3
    values = table.set_index(["sex", "age_start", "age_end"])["value"]
    assert values.to_dict() == pytest.approx(
        {
            ("Female", 20.0, 25.0): 150.0,
            ("Female", 25.0, 30.0): 200.0,
            ("Male", 20.0, 25.0): 0.0,
        }
    )


def test_each_vehicle_key_gives_the_female_values_of_its_own_data_need(write_result):
    """Each key in `DATA_NEED_NAMES` gives the values of its own CSV, without the male rows,
    for all five quintiles."""
    values = {name: float(i) for i, name in enumerate(loader.DATA_NEED_NAMES.values(), 1)}
    assert len(values) == len(loader.DATA_NEED_NAMES)
    for name, value in values.items():
        path = f"{name.replace('.', '/')}/india/rice.csv"
        write_result(path, "sex,value", f"female,{value}", f"male,{value + 100}")
    for key, name in loader.DATA_NEED_NAMES.items():
        data = loader.get_data(key, "India", True, vehicle="rice")
        assert data["value"].tolist() == [values[name]] * 5, key
        assert set(data.index.get_level_values("wealth_quintile")) == {1, 2, 3, 4, 5}, key


def test_vehicle_keys_give_the_values_of_the_intervention_scenario(write_result):
    """If a data need varies by scenario, the key gives the values of `intervention`, and
    the index has no `scenario` level."""
    write_result(
        "iron_intervention_coverage/india/rice.csv",
        "scenario,value",
        "intervention,0.5",
        "intervention_25_nrv,0.7",
    )
    key = data_keys.IRON_FORTIFICATION.INTERVENTION_COVERAGE
    data = loader.get_data(key, "India", True, vehicle="rice")
    assert data["value"].tolist() == [0.5] * 5
    assert "scenario" not in data.index.names


def test_hemoglobin_disparities_combine_the_two_groups(write_result):
    """The disparities are all the rows of pregnant women, and the rows of girls of age 5 to
    15 who are not pregnant."""
    header = "age_start,age_end,sex,wealth_quintile,value"
    write_result(
        "hemoglobin_pregnant/sd/india.csv", header, "15,30,female,1,1.1", "30,50,female,1,1.2"
    )
    write_result(
        "hemoglobin_not_pregnant/sd/india.csv",
        header,
        "5,15,female,1,0.9",
        "15,30,female,1,0.8",
    )
    disparities = loader._load_hemoglobin_disparities("sd", "India")
    assert disparities.index.is_unique
    by_age = disparities.droplevel(["sex", "wealth_quintile"]).to_dict()
    assert by_age == {(5.0, 15.0): 0.9, (15.0, 30.0): 1.1, (30.0, 50.0): 1.2}


def test_maternal_disorders_disparities_have_five_quintiles():
    """For each location with iron arms, the disparities have one value for each quintile."""
    for location in {arm.location for arm in _get_iron_arms()}:
        disparities = loader._load_maternal_disorders_incidence_disparities(location.title())
        assert disparities.index.names == ["sex", "wealth_quintile"]
        assert disparities.index.is_unique
        assert set(disparities.index) == {("Female", quintile) for quintile in range(1, 6)}
