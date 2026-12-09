"""Tests for per-(location, vehicle) intervention scenarios in ``config_utils``.

``custom_intervention_scenarios`` is keyed by location *and* vehicle because a
location can mix vehicles with different scenario sets: nigeria's rice and
bouillon programs use the single default ``intervention`` scenario, while its
folate-only salt program has 25% and 100% NRV dose scenarios. Most tests here
run against a scratch config directory so they do not depend on what the
repository's config currently lists; the last group checks the committed config.
"""

import importlib.util
import textwrap
from pathlib import Path

import pandas as pd
import pytest

from lsff_utils import config_utils

REPO_ROOT = Path(__file__).resolve().parent.parent

COMBOS_CSV = """\
location,fortificant,vehicle
nigeria,all,rice
nigeria,folate,salt
ethiopia,folate,salt
"""

CONFIG_YAML = """\
all_fortificants: ["folate", "iron"]
custom_intervention_scenarios:
  nigeria:
    salt:
      - intervention_25_nrv
      - intervention_100_nrv
  ethiopia:
    salt:
      - intervention_45_ppm
"""


@pytest.fixture
def config_dir(tmp_path, monkeypatch):
    """Point ``config_utils`` at a scratch config directory, and return a writer for it."""
    monkeypatch.setattr(config_utils, "CONFIG_DIR", tmp_path)

    def write(config_yaml=CONFIG_YAML, combos_csv=COMBOS_CSV):
        (tmp_path / "config.yaml").write_text(textwrap.dedent(config_yaml))
        (tmp_path / "location_fortificant_vehicles.csv").write_text(combos_csv)

    write()
    return write


def _scenario_table():
    df = config_utils.get_location_fortificant_vehicle_intervention_scenarios()
    return set(
        df[["location", "fortificant", "vehicle", "intervention_scenario"]].itertuples(
            index=False, name=None
        )
    )


# ---------------------------------------------------------------------------
# get_intervention_scenarios
# ---------------------------------------------------------------------------


def test_listed_pair_gets_its_custom_scenarios(config_dir) -> None:
    assert config_utils.get_intervention_scenarios("nigeria", "salt") == [
        "intervention_25_nrv",
        "intervention_100_nrv",
    ]


def test_other_vehicle_in_same_location_keeps_default(config_dir) -> None:
    """The point of the vehicle key: nigeria/salt's scenarios must not leak onto nigeria/rice."""
    assert config_utils.get_intervention_scenarios("nigeria", "rice") == ["intervention"]


def test_unlisted_location_gets_default(config_dir) -> None:
    assert config_utils.get_intervention_scenarios("india", "rice") == ["intervention"]


def test_missing_block_means_everything_is_default(config_dir) -> None:
    config_dir(config_yaml='all_fortificants: ["folate", "iron"]\n')
    assert config_utils.get_intervention_scenarios("nigeria", "salt") == ["intervention"]


def test_explicit_config_is_used_instead_of_file(config_dir) -> None:
    config = {"custom_intervention_scenarios": {"india": {"rice": ["pds_80"]}}}
    assert config_utils.get_intervention_scenarios("india", "rice", config) == ["pds_80"]
    # ...and the file's entries are not consulted.
    assert config_utils.get_intervention_scenarios("nigeria", "salt", config) == [
        "intervention"
    ]


def test_returned_list_is_a_copy(config_dir) -> None:
    """Callers append to these lists; that must not change the default for everyone else."""
    config_utils.get_intervention_scenarios("india", "rice").append("oops")
    assert config_utils.get_intervention_scenarios("india", "rice") == ["intervention"]


@pytest.mark.parametrize(
    "block, match",
    [
        # The old location-level layout is rejected rather than misread as
        # vehicles named after scenarios.
        ({"ethiopia": ["intervention_25_nrv"]}, "must map vehicle"),
        ({"ethiopia": {"salt": []}}, "non-empty list"),
        ({"ethiopia": {"salt": "intervention_25_nrv"}}, "non-empty list"),
    ],
)
def test_malformed_block_raises(config_dir, block, match) -> None:
    config = {"custom_intervention_scenarios": block}
    with pytest.raises(ValueError, match=match):
        config_utils.get_intervention_scenarios("ethiopia", "salt", config)


# ---------------------------------------------------------------------------
# get_location_fortificant_vehicle_intervention_scenarios
# ---------------------------------------------------------------------------


def test_scenarios_expand_per_location_vehicle(config_dir) -> None:
    assert _scenario_table() == {
        # "all" expands to both fortificants, each with the default scenario
        ("nigeria", "folate", "rice", "intervention"),
        ("nigeria", "iron", "rice", "intervention"),
        # nigeria/salt gets its own scenarios, and not the default
        ("nigeria", "folate", "salt", "intervention_25_nrv"),
        ("nigeria", "folate", "salt", "intervention_100_nrv"),
        ("ethiopia", "folate", "salt", "intervention_45_ppm"),
    }


def test_no_duplicate_rows(config_dir) -> None:
    df = config_utils.get_location_fortificant_vehicle_intervention_scenarios()
    assert not df.duplicated().any()
    assert df.index.is_unique


def test_custom_entry_for_unconfigured_pair_raises(config_dir) -> None:
    """A typo'd location or vehicle would otherwise silently fall back to the default."""
    # Appended under custom_intervention_scenarios, alongside the real nigeria entry.
    config_dir(config_yaml=CONFIG_YAML + "  nigera:\n    salt: [intervention_25_nrv]\n")
    with pytest.raises(ValueError, match="nigera"):
        config_utils.get_location_fortificant_vehicle_intervention_scenarios()


def test_unknown_fortificant_raises(config_dir) -> None:
    config_dir(combos_csv=COMBOS_CSV + "nigeria,zinc,wheat\n")
    with pytest.raises(ValueError, match="zinc"):
        config_utils.get_location_fortificant_vehicle_intervention_scenarios()


def test_configured_combos_follow_scenarios(config_dir) -> None:
    combos = config_utils.get_configured_combos(
        ["location", "vehicle", "intervention_scenario"], stage="results"
    )
    assert sorted(tuple(c) for c in combos) == sorted(
        [
            ("nigeria", "rice", "intervention"),
            ("nigeria", "salt", "intervention_25_nrv"),
            ("nigeria", "salt", "intervention_100_nrv"),
            ("ethiopia", "salt", "intervention_45_ppm"),
        ]
    )


# ---------------------------------------------------------------------------
# run_through: how far the pipeline takes each arm
# ---------------------------------------------------------------------------

STAGED_COMBOS_CSV = """\
location,fortificant,vehicle,run_through
nigeria,all,rice,results
nigeria,folate,salt,data_prep
ethiopia,folate,salt,
india,iron,salt,none
"""


def _pairs(stage):
    return sorted(
        tuple(c)
        for c in config_utils.get_configured_combos(["location", "vehicle"], stage=stage)
    )


def test_missing_run_through_column_means_results(config_dir) -> None:
    """Files written before the column existed run everything, as before."""
    assert (
        _pairs("results")
        == _pairs("data_prep")
        == [("ethiopia", "salt"), ("nigeria", "rice"), ("nigeria", "salt")]
    )


def test_stages_are_cumulative(config_dir) -> None:
    config_dir(combos_csv=STAGED_COMBOS_CSV)
    # blank means results; data_prep arms are prepped but get no results; none runs nothing
    assert _pairs("results") == [("ethiopia", "salt"), ("nigeria", "rice")]
    assert _pairs("data_prep") == [
        ("ethiopia", "salt"),
        ("nigeria", "rice"),
        ("nigeria", "salt"),
    ]
    assert ("india", "salt") in _pairs("none")


def test_stage_is_required(config_dir) -> None:
    with pytest.raises(TypeError):
        config_utils.get_configured_combos(["location", "vehicle"])


def test_unfiltered_table_lists_every_arm(config_dir) -> None:
    """Per-arm questions (scenarios, pathways) see arms at every stage."""
    config_dir(combos_csv=STAGED_COMBOS_CSV)
    df = config_utils.get_location_fortificant_vehicle_intervention_scenarios()
    assert ("india", "salt") in set(zip(df.location, df.vehicle))
    assert config_utils.get_combo_pathways("india", "salt")["has_simulations"] is True


def test_custom_scenarios_allowed_for_arm_that_does_not_run(config_dir) -> None:
    """config.yaml can keep an arm's scenarios while the arm is at 'none'."""
    config_dir(
        combos_csv=STAGED_COMBOS_CSV.replace(
            "nigeria,folate,salt,data_prep", "nigeria,folate,salt,none"
        )
    )
    assert _pairs("data_prep") == [("ethiopia", "salt"), ("nigeria", "rice")]


@pytest.mark.parametrize(
    "combos_csv, match",
    [
        (
            "location,fortificant,vehicle,run_through\nnigeria,all,rice,simulations\n",
            "unknown run_through",
        ),
        (
            "location,fortificant,vehicle,run_through\nnigeria,iron,salt,results\nnigeria,folate,salt,none\n",
            "same run_through",
        ),
    ],
)
def test_bad_run_through_raises(config_dir, combos_csv, match) -> None:
    config_dir(config_yaml='all_fortificants: ["folate", "iron"]\n', combos_csv=combos_csv)
    with pytest.raises(ValueError, match=match):
        config_utils.get_location_fortificant_vehicles()


def test_unknown_stage_raises(config_dir) -> None:
    with pytest.raises(ValueError, match="unknown stage"):
        config_utils.get_configured_combos(["location"], stage="simulation")


def test_scenario_comparisons_follow_stage(config_dir, tmp_path) -> None:
    config_dir(combos_csv=STAGED_COMBOS_CSV)
    (tmp_path / "location_vehicle_scenario_comparisons.csv").write_text(
        "location,vehicle,baseline,intervention,custom_name\n"
        "nigeria,rice,baseline,intervention,\n"
        "nigeria,salt,baseline,intervention_25_nrv,\n"
        "india,salt,baseline,intervention,\n"
    )
    pairs = lambda df: list(zip(df.location, df.vehicle))  # noqa: E731
    assert pairs(config_utils.get_scenario_comparisons()) == [("nigeria", "rice")]
    assert pairs(config_utils.get_scenario_comparisons(stage="data_prep")) == [
        ("nigeria", "rice"),
        ("nigeria", "salt"),
    ]


def test_scenario_comparison_for_unlisted_pair_raises(config_dir, tmp_path) -> None:
    (tmp_path / "location_vehicle_scenario_comparisons.csv").write_text(
        "location,vehicle,baseline,intervention,custom_name\n"
        "nigera,rice,baseline,intervention,\n"
    )
    with pytest.raises(ValueError, match="nigera"):
        config_utils.get_scenario_comparisons()


# ---------------------------------------------------------------------------
# get_combo_pathways
# ---------------------------------------------------------------------------

PATHWAY_COMBOS_CSV = """\
location,fortificant,vehicle
india,all,rice
nigeria,folate,salt
nigeria,iron,wheat
ethiopia,folate,salt
"""


@pytest.mark.parametrize(
    "location, vehicle, expected",
    [
        # iron + folate: everything
        ("india", "rice", (True, True, True)),
        # folate-only, not opted in to the anemia pathway: NTD only
        ("nigeria", "salt", (False, False, True)),
        # folate-only, listed in folate_anemia_vehicles: NTD + anemia, no sims
        ("ethiopia", "salt", (False, True, True)),
        # iron-only: sims + anemia, no NTD
        ("nigeria", "wheat", (True, True, False)),
    ],
)
def test_combo_pathways(config_dir, location, vehicle, expected) -> None:
    config_dir(
        config_yaml=CONFIG_YAML + "folate_anemia_vehicles:\n  ethiopia: [salt]\n",
        combos_csv=PATHWAY_COMBOS_CSV,
    )
    pathways = config_utils.get_combo_pathways(location, vehicle)
    assert list(pathways) == ["has_simulations", "has_anemia_model", "has_ntd_model"]
    assert tuple(pathways.values()) == expected
    # papermill turns "-p name True/False" into a bool only for these exact spellings
    assert all(type(v) is bool for v in pathways.values())


def test_combo_pathways_without_folate_anemia_block(config_dir) -> None:
    """No folate_anemia_vehicles key means no folate-only combo has an anemia pathway."""
    config_dir(combos_csv=PATHWAY_COMBOS_CSV)
    assert config_utils.get_combo_pathways("ethiopia", "salt")["has_anemia_model"] is False


def test_combo_pathways_unconfigured_pair_raises(config_dir) -> None:
    with pytest.raises(ValueError, match="not in location_fortificant_vehicles"):
        config_utils.get_combo_pathways("nigeria", "wheat")


# ---------------------------------------------------------------------------
# The committed config
# ---------------------------------------------------------------------------


def _load_config_utils_from_checkout():
    """Load ``config_utils`` from this checkout so it reads this checkout's ``0050_config``.

    ``CONFIG_DIR`` is derived from ``__file__``; under a non-editable install
    (as in CI) it would point into site-packages. See ``test_paths.py``.
    """
    source = REPO_ROOT / "src" / "lsff_utils" / "config_utils.py"
    spec = importlib.util.spec_from_file_location("_lsff_config_utils_under_test", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_committed_config_loads_and_is_consistent() -> None:
    """The committed config parses, and every custom entry names a configured pair."""
    checkout_config_utils = _load_config_utils_from_checkout()
    df = checkout_config_utils.get_location_fortificant_vehicle_intervention_scenarios()
    assert not df.duplicated().any()
    for location, vehicle in (
        df[["location", "vehicle"]].drop_duplicates().itertuples(index=False)
    ):
        scenarios = set(
            df[(df.location == location) & (df.vehicle == vehicle)].intervention_scenario
        )
        assert scenarios == set(
            checkout_config_utils.get_intervention_scenarios(location, vehicle)
        )


def test_scenario_comparisons_reference_configured_scenarios() -> None:
    """Every row of location_vehicle_scenario_comparisons.csv must name scenarios that exist.

    The results spreadsheet and plots look these scenarios up by name, so a
    comparison naming an unconfigured scenario fails only at the end of a run.
    """
    checkout_config_utils = _load_config_utils_from_checkout()
    comparisons = pd.read_csv(
        checkout_config_utils.CONFIG_DIR / "location_vehicle_scenario_comparisons.csv"
    )
    for row in comparisons.itertuples(index=False):
        available = {"zero", "baseline"} | set(
            checkout_config_utils.get_intervention_scenarios(row.location, row.vehicle)
        )
        assert {row.baseline, row.intervention} <= available, row


def test_committed_scenario_comparisons_name_listed_arms() -> None:
    """Every comparison names a listed arm (get_scenario_comparisons raises otherwise)."""
    checkout_config_utils = _load_config_utils_from_checkout()
    checkout_config_utils.get_scenario_comparisons()


def test_committed_template_combo_runs_through_results() -> None:
    """The 5000 notebooks read india/rice's files as a template, so it must run through results."""
    checkout_config_utils = _load_config_utils_from_checkout()
    pairs = [
        tuple(c)
        for c in checkout_config_utils.get_configured_combos(
            ["location", "vehicle"], stage="results"
        )
    ]
    assert ("india", "rice") in pairs


def test_committed_template_combo_has_every_pathway() -> None:
    """The 5000 notebooks build zero-valued stand-ins from india/rice's files, so
    india/rice must produce all of them (the 5000 Snakefile asserts this too)."""
    checkout_config_utils = _load_config_utils_from_checkout()
    assert all(checkout_config_utils.get_combo_pathways("india", "rice").values())


# ---------------------------------------------------------------------------
# hces_consumption
# ---------------------------------------------------------------------------


def test_hces_consumption_pairs(config_dir) -> None:
    config_dir(config_yaml=CONFIG_YAML + "hces_consumption:\n  nigeria: [rice]\n")
    assert config_utils.get_hces_consumption_pairs() == {("nigeria", "rice")}
    assert config_utils.consumption_from_hces("nigeria", "rice")
    assert not config_utils.consumption_from_hces("nigeria", "salt")


def test_hces_consumption_defaults_to_none(config_dir) -> None:
    assert config_utils.get_hces_consumption_pairs() == set()


def test_hces_consumption_for_unlisted_pair_raises(config_dir) -> None:
    config_dir(config_yaml=CONFIG_YAML + "hces_consumption:\n  india: [wheat]\n")
    with pytest.raises(ValueError, match="hces_consumption"):
        config_utils.get_hces_consumption_pairs()


def test_committed_config_takes_india_rice_wheat_and_salt_consumption_from_hces() -> None:
    checkout_config_utils = _load_config_utils_from_checkout()
    assert checkout_config_utils.get_hces_consumption_pairs() == {
        ("india", "rice"),
        ("india", "wheat"),
        ("india", "salt"),
    }
