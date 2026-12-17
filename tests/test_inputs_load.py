from pathlib import Path

import pandas as pd
import pytest

from lsff_utils import config_utils
from lsff_utils.data_prep.inputs import DATA_NEED_KINDS, Arm, InputError, parser
from lsff_utils.data_prep.inputs.arms import build_arms
from lsff_utils.data_prep.inputs.data_need import GatesSourceValue, Source
from lsff_utils.data_prep.inputs.errors import ProblemCollector
from lsff_utils.data_prep.inputs.layout import Scope
from lsff_utils.data_prep.strategies import UNITS, StrategyRegistry
from tests.conftest import NIGERIA_WHEAT, load, use_sample_strategies

with use_sample_strategies():
    SAMPLE_STRATEGIES = StrategyRegistry()


REAL_CONFIG_DIR = Path(__file__).resolve().parents[1] / "0050_config"


@pytest.fixture
def real_arms(monkeypatch: pytest.MonkeyPatch) -> list[Arm]:
    """The arms that the real arm list configures, including `none` arms.

    The config directory comes from the location of this file. `config_utils.CONFIG_DIR`
    comes from the location of the installed module, which is outside the repository when
    the package is not installed in editable mode, as in CI.
    """
    monkeypatch.setattr(config_utils, "CONFIG_DIR", REAL_CONFIG_DIR)
    return build_arms(config_utils.get_location_fortificant_vehicle_intervention_scenarios())


def test_sample_inputs_load_into_tables_call_accepts(inputs_dir):
    inputs = load(inputs_dir)

    arm = inputs[("nigeria", "wheat")]
    assert set(arm) == {
        "consumption",
        "u5_consumption",
        "fortifiability",
        "iron_baseline_concentration",
        "folate_baseline_concentration",
        "wheat_hb_effect",
    }

    consumption = arm["consumption"]
    strategy = SAMPLE_STRATEGIES.get_strategy(consumption.compute_strategy)
    result = strategy.call(consumption.parameters)
    assert set(result.value_name) == {"share", "mean", "sd"}
    assert len(result) == 15

    concentration = arm["iron_baseline_concentration"]
    strategy = SAMPLE_STRATEGIES.get_strategy(concentration.compute_strategy)
    result = strategy.call(concentration.parameters)
    assert result.value.tolist() == [40.0]


def test_resolved_need_points_at_its_yaml(inputs_dir):
    consumption = load(inputs_dir)[("nigeria", "wheat")]["consumption"]
    assert consumption.path == "nigeria/wheat.yaml"
    assert consumption.line == 1


def test_arm_that_does_not_run_data_prep_is_ignored(inputs_dir):
    (inputs_dir / "nigeria" / "rice.yaml").write_text("not: [valid")
    rice = Arm("nigeria", "rice", ("iron",), ("intervention",), run_through="none")
    inputs = load(inputs_dir, arms=(NIGERIA_WHEAT, rice))
    assert ("nigeria", "rice") not in inputs


def test_inactive_arm_needs_no_file(inputs_dir):
    assert not (inputs_dir / "nigeria" / "rice.yaml").exists()
    rice = Arm("nigeria", "rice", ("iron",), ("intervention",), run_through="none")
    inputs = load(inputs_dir, arms=(NIGERIA_WHEAT, rice))
    assert ("nigeria", "rice") not in inputs


def test_empty_file_has_no_data_needs(inputs_dir):
    assert (inputs_dir / "nigeria" / "location.yaml").read_text().startswith("#")
    assert ("nigeria", "wheat") in load(inputs_dir)


def test_real_kinds_are_well_formed():
    names = {need.name for need in DATA_NEED_KINDS}
    assert {
        "consumption",
        "u5_consumption",
        "fortifiability",
        "{fortificant}_baseline_coverage",
        "{fortificant}_baseline_effectiveness",
        "{fortificant}_baseline_concentration",
        "{fortificant}_intervention_coverage",
        "{fortificant}_intervention_effectiveness",
        "{fortificant}_intervention_concentration",
        "{vehicle}_hb_effect",
        "bw_effect",
    } <= names
    for need in DATA_NEED_KINDS:
        assert isinstance(need.scope, Scope), need.name
        assert set(need.units.values()) <= UNITS, need.name
        assert need.varies_by_scenario == ("_intervention_" in need.name), need.name


def test_real_kinds_expand_for_every_configured_arm(real_arms):
    arms = [arm for arm in real_arms if arm.run_through != "none"]
    allowed_data_needs_by_path = parser._build_allowed_data_needs(DATA_NEED_KINDS, arms)
    for arm in arms:
        assert (
            "consumption" in allowed_data_needs_by_path[f"{arm.location}/{arm.vehicle}.yaml"]
        )


def test_build_allowed_data_needs_fills_in_the_names_of_each_file():
    allowed_data_needs_by_path = parser._build_allowed_data_needs(
        DATA_NEED_KINDS, [Arm("nigeria", "wheat", ("iron", "folate"), ("intervention",))]
    )
    assert "iron_baseline_concentration" in allowed_data_needs_by_path["nigeria/wheat.yaml"]
    assert "folate_intervention_coverage" in allowed_data_needs_by_path["nigeria/wheat.yaml"]
    assert "u5_consumption" in allowed_data_needs_by_path["nigeria/wheat.yaml"]
    iron_concentration = allowed_data_needs_by_path["nigeria/wheat.yaml"][
        "iron_baseline_concentration"
    ]
    assert iron_concentration.name == "iron_baseline_concentration"
    assert iron_concentration.kind.name == "{fortificant}_baseline_concentration"
    assert "wheat_hb_effect" in allowed_data_needs_by_path["global.yaml"]
    assert allowed_data_needs_by_path["global.yaml"]["bw_effect"].kind.name == "bw_effect"


def test_build_allowed_data_needs_records_the_arms_that_require_each_name():
    wheat = Arm("nigeria", "wheat", ("iron", "folate"), ("intervention",))
    rice = Arm("nigeria", "rice", ("folate",), ("intervention",))
    salt = Arm("india", "salt", ("iron",), ("intervention",))
    allowed_data_needs_by_path = parser._build_allowed_data_needs(
        DATA_NEED_KINDS, [wheat, rice, salt]
    )
    # Every arm requires fortifiability, in its own file
    assert allowed_data_needs_by_path["nigeria/wheat.yaml"][
        "fortifiability"
    ].requiring_arms == [wheat]
    # Only Nigeria arms require u5_consumption
    assert allowed_data_needs_by_path["nigeria/rice.yaml"][
        "u5_consumption"
    ].requiring_arms == [rice]
    assert (
        allowed_data_needs_by_path["india/salt.yaml"]["u5_consumption"].requiring_arms == []
    )
    # Only arms with iron require the global effects, and the arms share global.yaml
    assert allowed_data_needs_by_path["global.yaml"]["wheat_hb_effect"].requiring_arms == [
        wheat
    ]
    assert allowed_data_needs_by_path["global.yaml"]["rice_hb_effect"].requiring_arms == []
    assert allowed_data_needs_by_path["global.yaml"]["bw_effect"].requiring_arms == [
        wheat,
        salt,
    ]


def test_build_arms_gives_one_arm_per_location_and_vehicle():
    rows = pd.DataFrame(
        [
            ("nigeria", "iron", "wheat", "low", "data_prep"),
            ("nigeria", "iron", "wheat", "high", "data_prep"),
            ("nigeria", "folate", "wheat", "low", "data_prep"),
            ("nigeria", "folate", "wheat", "high", "data_prep"),
            ("nigeria", "iron", "wheat", "low", "data_prep"),
            ("nigeria", "iron", "wheat", "high", "data_prep"),
            ("india", "iron", "salt", "intervention", "none"),
        ],
        columns=[
            "location",
            "fortificant",
            "vehicle",
            "intervention_scenario",
            "run_through",
        ],
    )
    assert build_arms(rows) == [
        Arm("nigeria", "wheat", ("folate", "iron"), ("low", "high"), "data_prep"),
        Arm("india", "salt", ("iron",), ("intervention",), "none"),
    ]


def test_configured_arms_come_from_the_arm_list(real_arms):
    arms = {(arm.location, arm.vehicle): arm for arm in real_arms}
    wheat = arms[("nigeria", "wheat")]
    assert set(wheat.fortificants) == {"iron", "folate"}
    assert wheat.scenarios == ("intervention",)
    assert wheat.run_through == "data_prep"
    assert arms[("india", "salt")].fortificants == ("iron",)
    assert arms[("ethiopia", "salt")].scenarios == (
        "intervention_25_nrv",
        "intervention_100_nrv",
        "intervention_45_ppm",
    )


def test_problem_collector_raises_every_problem_when_the_block_ends():
    reached_the_end = False
    with pytest.raises(InputError) as error:
        with ProblemCollector() as problems:
            problems.add("global.yaml", 3, "first")
            assert problems.count == 1
            problems.add("nigeria/wheat.yaml", 7, "second")
            reached_the_end = True
    assert reached_the_end
    assert str(error.value) == "global.yaml:3: first\nnigeria/wheat.yaml:7: second"


def test_problem_collector_raises_nothing_without_problems():
    with ProblemCollector() as problems:
        assert problems.count == 0


def test_problem_collector_does_not_hide_another_error():
    with pytest.raises(KeyError):
        with ProblemCollector() as problems:
            problems.add("global.yaml", 1, "a problem")
            raise KeyError("another error")


def test_sources_are_typed(inputs_dir):
    consumption = load(inputs_dir)[("nigeria", "wheat")]["consumption"]
    nfcms = consumption.sources["nfcms_2021"]
    assert nfcms.citation == "NFCMS 2021, Tables 146 and 147"
    assert nfcms.year is None
    assert nfcms.value_names == ["share", "mean", "sd"]
    share = nfcms.get_value("share")
    assert (share.unit, share.file, share.line) == ("%", "nigeria_wheat_share.csv", 14)
    assert share.value is None
    with pytest.raises(RuntimeError, match="'nfcms_2021' has named values"):
        nfcms.get_value()

    other = consumption.sources["other_survey"]
    assert other.value_names == []
    other_value = other.get_value()
    assert (other_value.value, other_value.unit, other_value.line) == (30.1, "g/day", 23)
    with pytest.raises(RuntimeError, match="'other_survey' has no named values"):
        other.get_value("mean")

    u5 = load(inputs_dir)[("nigeria", "wheat")]["u5_consumption"]
    mean = u5.sources["nfcms_u5_mean"].get_value()
    assert (mean.file, mean.value, mean.unit) == ("nigeria_u5_mean.csv", None, "g/day")


def test_lookup_source_gives_its_filters():
    fields = {
        "values": {
            "share": {"metric": "coverage", "wealth_quintile": "total", "units": "proportion"}
        }
    }
    source = Source.from_fields("gates_foundation", fields, line=3)
    assert source.citation is None
    share = source.get_value("share")
    assert isinstance(share, GatesSourceValue)
    assert (share.metric, share.year, share.wealth_quintile) == ("coverage", None, "total")
    assert share.filters == {"metric": "coverage", "wealth_quintile": "total"}
    assert (share.unit, share.value, share.file) == ("proportion", None, None)


def test_data_needs_are_typed(inputs_dir):
    consumption = load(inputs_dir)[("nigeria", "wheat")]["consumption"]
    assert consumption.reason == "NFCMS share and mean; NFCMS SD applied to consumers"
    assert consumption.decider == "research team"
    assert str(consumption.date_of_decision) == "2026-10-02"
    assert consumption.compute_strategy == "consumer_cv"
    references = consumption.parameter_references
    assert {name: str(reference) for name, reference in references.items()} == {
        "share": "nfcms_2021.share",
        "mean": "nfcms_2021.mean",
        "survey_sd": "nfcms_2021.sd",
    }
    mean = references["mean"]
    assert (mean.source_name, mean.value_name, mean.line) == ("nfcms_2021", "mean", 8)
    assert consumption.line == 1
    assert consumption.get_source_value(mean).unit == "g/day"

    u5 = load(inputs_dir)[("nigeria", "wheat")]["u5_consumption"]
    sd = u5.parameter_references["sd"]
    assert (sd.source_name, sd.value_name, str(sd)) == ("nfcms_u5_sd", None, "nfcms_u5_sd")
