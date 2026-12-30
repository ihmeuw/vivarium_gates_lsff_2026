import dataclasses
from pathlib import Path

import pandas as pd
import pytest

from lsff_utils import config_utils
from lsff_utils.data_prep import arms, compute, layout, outputs
from lsff_utils.data_prep.arms import Arm
from lsff_utils.data_prep.compute.strategies import UNITS
from lsff_utils.data_prep.inputs import DATA_NEED_KINDS, InputError, load_inputs, parser
from lsff_utils.data_prep.inputs.errors import ProblemCollector
from lsff_utils.data_prep.inputs.source import Source
from lsff_utils.data_prep.layout import Scope
from tests.conftest import INDIA_RICE, NIGERIA_WHEAT, line_of, load

REPO_ROOT = Path(__file__).resolve().parents[1]
REAL_CONFIG_DIR = REPO_ROOT / "0050_config"


@pytest.fixture
def real_arms(monkeypatch: pytest.MonkeyPatch) -> list[Arm]:
    """The arms that the real arm list configures, including `none` arms.

    The config directory comes from the location of this file. `config_utils.CONFIG_DIR`
    comes from the location of the installed module, which is outside the repository when
    the package is not installed in editable mode, as in CI.
    """
    monkeypatch.setattr(config_utils, "CONFIG_DIR", REAL_CONFIG_DIR)
    return arms.get_configured_arms()


def test_sample_inputs_load_into_tables_call_accepts(inputs_dir):
    arm = load(inputs_dir)
    assert set(arm) == {
        "consumption.share",
        "consumption.mean",
        "consumption.sd",
        "u5_consumption.mean",
        "u5_consumption.sd",
        "fortifiability",
        "iron_baseline_concentration",
        "folate_baseline_concentration",
    }
    assert set(load(inputs_dir, "global.yaml")) == {"wheat_hb_effect"}
    assert set(load(inputs_dir, "nigeria/location.yaml")) == {
        "wealth_quintile_probabilities",
        "birth_weight_disparities",
        "hemoglobin_pregnant.mean",
        "hemoglobin_pregnant.sd",
        "hemoglobin_not_pregnant.mean",
        "hemoglobin_not_pregnant.sd",
    }

    # A strategy that returns one number for each wealth quintile
    consumption_sd = arm["consumption.sd"]
    result = consumption_sd.compute_strategy.call(consumption_sd.parameters)
    assert set(result.value_name) == {"value"}
    assert len(result) == 5

    # A strategy that returns one number for each sex and age group
    u5_sd = arm["u5_consumption.sd"]
    result = u5_sd.compute_strategy.call(u5_sd.parameters)
    assert set(result.value_name) == {"value"}
    assert len(result) == 4

    concentration = arm["iron_baseline_concentration"]
    result = concentration.compute_strategy.call(concentration.parameters)
    assert result.value.tolist() == [40.0]


def test_resolved_need_points_at_its_yaml(inputs_dir):
    arm = load(inputs_dir)
    path = inputs_dir / "nigeria" / "wheat.yaml"
    fortifiability = arm["fortifiability"]
    assert fortifiability.path == "nigeria/wheat.yaml"
    assert fortifiability.line == line_of(path, "fortifiability:") == 63
    # A data need in a group points at its key under `data_needs`
    share = arm["consumption.share"]
    assert share.path == "nigeria/wheat.yaml"
    assert share.line == 23


def test_other_inputs_files_are_not_read(inputs_dir):
    """An invalid or missing file of another active arm does not stop a file from loading."""
    (inputs_dir / "nigeria" / "rice.yaml").write_text("not: [valid")
    rice = Arm("nigeria", "rice", ("iron",), ("intervention",))
    salt = Arm("nigeria", "salt", ("iron",), ("intervention",))
    assert not (inputs_dir / salt.file).exists()
    assert "fortifiability" in load(inputs_dir, arms=(NIGERIA_WHEAT, rice, salt))


def test_missing_arm_file_raises(inputs_dir):
    (inputs_dir / NIGERIA_WHEAT.file).unlink()
    with pytest.raises(InputError, match="nigeria/wheat.yaml does not exist"):
        load(inputs_dir)


def test_missing_shared_file_has_no_data_needs(inputs_dir):
    (inputs_dir / "india" / "location.yaml").unlink()
    assert load(inputs_dir, "india/location.yaml", (NIGERIA_WHEAT, INDIA_RICE)) == {}


def test_empty_file_has_no_data_needs(inputs_dir):
    assert (inputs_dir / "india" / "location.yaml").read_text().startswith("#")
    assert load(inputs_dir, "india/location.yaml", (NIGERIA_WHEAT, INDIA_RICE)) == {}


def test_real_kinds_are_well_formed():
    names = {need.name for need in DATA_NEED_KINDS}
    assert {
        "consumption.share",
        "consumption.mean",
        "consumption.sd",
        "fortifiability",
        "{fortificant}_baseline_any_coverage",
        "{fortificant}_baseline_full_coverage",
        "{fortificant}_baseline_effectiveness",
        "{fortificant}_baseline_concentration",
        "{fortificant}_intervention_coverage",
        "{fortificant}_intervention_effectiveness",
        "{fortificant}_intervention_concentration",
        "{vehicle}_hb_effect",
        "bw_effect",
        "partial_coverage_amount.mean",
        "partial_coverage_amount.sd",
        "wealth_quintile_probabilities_pregnant",
        "wealth_quintile_probabilities_not_pregnant",
        "hemoglobin_pregnant.mean",
        "hemoglobin_pregnant.sd",
        "hemoglobin_not_pregnant.mean",
        "hemoglobin_not_pregnant.sd",
        "maternal_disorders_incidence_disparities",
        "birth_weight_disparities",
    } <= names
    # A group is not a kind of its own
    assert not {"consumption", "hemoglobin_pregnant"} & names
    for need in DATA_NEED_KINDS:
        assert isinstance(need.scope, Scope), need.name
        assert need.unit in UNITS, need.name
        assert need.varies_by_scenario == ("_intervention_" in need.name), need.name


def test_real_kinds_expand_for_every_configured_arm(real_arms):
    arms = [arm for arm in real_arms if arm.run_through != "none"]
    allowed_contents_by_path = parser._build_allowed_contents(DATA_NEED_KINDS, arms)
    for arm in arms:
        allowed_contents = allowed_contents_by_path[f"{arm.location}/{arm.vehicle}.yaml"]
        assert set(allowed_contents.groups["consumption"]) == {"share", "mean", "sd"}, arm
        # A group is not a data need
        assert "consumption" not in allowed_contents.data_needs, arm


def test_build_allowed_contents_fills_in_the_names_of_each_file():
    allowed_contents_by_path = parser._build_allowed_contents(
        DATA_NEED_KINDS, [Arm("nigeria", "wheat", ("iron", "folate"), ("intervention",))]
    )
    wheat = allowed_contents_by_path["nigeria/wheat.yaml"]
    global_data_needs = allowed_contents_by_path["global.yaml"].data_needs
    assert "iron_baseline_concentration" in wheat.data_needs
    assert "folate_intervention_coverage" in wheat.data_needs
    assert "mean" in wheat.groups["consumption"]
    iron_concentration = wheat.data_needs["iron_baseline_concentration"]
    assert iron_concentration.kind.name == "{fortificant}_baseline_concentration"
    assert "wheat_hb_effect" in global_data_needs
    assert global_data_needs["bw_effect"].kind.name == "bw_effect"


def test_microdata_kinds_have_their_scopes_and_units():
    kinds = {need.name: need for need in DATA_NEED_KINDS}
    expected = {
        "partial_coverage_amount.mean": (Scope.ARM, "proportion"),
        "partial_coverage_amount.sd": (Scope.ARM, "proportion"),
        "wealth_quintile_probabilities_pregnant": (Scope.LOCATION, "proportion"),
        "wealth_quintile_probabilities_not_pregnant": (Scope.LOCATION, "proportion"),
        "hemoglobin_pregnant.mean": (Scope.LOCATION, "g/L"),
        "hemoglobin_pregnant.sd": (Scope.LOCATION, "g/L"),
        "hemoglobin_not_pregnant.mean": (Scope.LOCATION, "g/L"),
        "hemoglobin_not_pregnant.sd": (Scope.LOCATION, "g/L"),
        "maternal_disorders_incidence_disparities": (Scope.LOCATION, "proportion"),
        "birth_weight_disparities": (Scope.LOCATION, "g"),
    }
    for name, (scope, unit) in expected.items():
        assert (kinds[name].scope, kinds[name].unit) == (scope, unit), name


def test_microdata_kinds_are_required_by_their_arms():
    india_rice = Arm("india", "rice", ("iron", "folate"), ("intervention",))
    india_wheat = Arm("india", "wheat", ("iron", "folate"), ("intervention",))
    ethiopia_wheat = Arm("ethiopia", "wheat", ("folate",), ("intervention",))
    arms = [india_rice, india_wheat, ethiopia_wheat]
    allowed_contents_by_path = parser._build_allowed_contents(DATA_NEED_KINDS, arms)
    # Only India rice requires the partial coverage amount, but any arm file may hold it
    rice = allowed_contents_by_path["india/rice.yaml"].groups["partial_coverage_amount"]
    wheat = allowed_contents_by_path["india/wheat.yaml"].groups["partial_coverage_amount"]
    assert rice["mean"].requiring_arms == [india_rice]
    assert wheat["mean"].requiring_arms == []
    # Only India rice requires full coverage, which differs from any coverage there
    rice_full = allowed_contents_by_path["india/rice.yaml"].data_needs[
        "iron_baseline_full_coverage"
    ]
    wheat_full = allowed_contents_by_path["india/wheat.yaml"].data_needs[
        "iron_baseline_full_coverage"
    ]
    assert rice_full.requiring_arms == [india_rice]
    assert wheat_full.requiring_arms == []
    # Every arm requires the DHS data needs of its location file
    india = allowed_contents_by_path["india/location.yaml"]
    ethiopia = allowed_contents_by_path["ethiopia/location.yaml"]
    assert india.data_needs["birth_weight_disparities"].requiring_arms == [
        india_rice,
        india_wheat,
    ]
    assert ethiopia.groups["hemoglobin_pregnant"]["sd"].requiring_arms == [ethiopia_wheat]
    # Only arms that fortify with iron require the maternal disorders disparities
    maternal = "maternal_disorders_incidence_disparities"
    assert india.data_needs[maternal].requiring_arms == [india_rice, india_wheat]
    assert ethiopia.data_needs[maternal].requiring_arms == []


def test_build_allowed_contents_records_the_arms_that_require_each_name():
    wheat = Arm("nigeria", "wheat", ("iron", "folate"), ("intervention",))
    rice = Arm("nigeria", "rice", ("folate",), ("intervention",))
    salt = Arm("india", "salt", ("iron",), ("intervention",))
    allowed_contents_by_path = parser._build_allowed_contents(
        DATA_NEED_KINDS, [wheat, rice, salt]
    )
    # Every arm requires fortifiability, in its own file
    wheat_data_needs = allowed_contents_by_path["nigeria/wheat.yaml"].data_needs
    assert wheat_data_needs["fortifiability"].requiring_arms == [wheat]
    # Every arm requires the data needs of `consumption`, in its own file
    rice_groups = allowed_contents_by_path["nigeria/rice.yaml"].groups
    assert rice_groups["consumption"]["mean"].requiring_arms == [rice]
    salt_groups = allowed_contents_by_path["india/salt.yaml"].groups
    assert salt_groups["consumption"]["mean"].requiring_arms == [salt]
    # Only arms with iron require the global effects, and the arms share global.yaml
    global_data_needs = allowed_contents_by_path["global.yaml"].data_needs
    assert global_data_needs["wheat_hb_effect"].requiring_arms == [wheat]
    assert global_data_needs["rice_hb_effect"].requiring_arms == []
    assert global_data_needs["bw_effect"].requiring_arms == [
        wheat,
        salt,
    ]


def test_configured_arms_are_one_per_location_and_vehicle(monkeypatch):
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
    monkeypatch.setattr(
        config_utils,
        "get_location_fortificant_vehicle_intervention_scenarios",
        lambda: rows,
    )
    assert arms.get_configured_arms() == [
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
    # The sources of the group `consumption`, which each of its data needs has
    consumption = load(inputs_dir)["consumption.sd"]
    nfcms = consumption.sources["nfcms_2021"]
    assert nfcms.citation == "NFCMS 2021, Tables 146 and 147"
    assert nfcms.year is None
    assert nfcms.value_names == ["share", "mean", "sd"]
    share = nfcms.get_value("share")
    assert (share.unit, share.file, share.line) == ("%", "nigeria_wheat_share.csv", 9)
    assert share.value is None
    with pytest.raises(RuntimeError, match="'nfcms_2021' has named values"):
        nfcms.get_value()

    other = consumption.sources["other_survey"]
    assert other.value_names == []
    other_value = other.get_value()
    assert (other_value.value, other_value.unit, other_value.line) == (30.1, "g/day", 18)
    with pytest.raises(RuntimeError, match="'other_survey' has no named values"):
        other.get_value("mean")

    u5 = load(inputs_dir)["u5_consumption.mean"]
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
    assert share.filters == {
        "year": "current",
        "metric": "coverage",
        "wealth_quintile": "total",
    }
    assert (share.unit, share.value, share.file) == ("proportion", None, None)


def test_source_that_is_not_a_lookup_has_no_filters():
    source = Source.from_fields("nfcms", {"value": 0.4, "units": "proportion"}, line=3)
    value = source.get_value()
    assert value.filters is None
    assert (value.value, value.file, value.unit) == (0.4, None, "proportion")


@pytest.mark.parametrize("name", ["dhs", "hces"])
def test_microdata_source_gives_only_the_filters_it_is_given(name):
    fields = {
        "values": {
            "mean": {
                "metric": "hemoglobin_mean_disparities",
                "sex": "female",
                "pregnant": "pregnant",
                "units": "g/L",
            }
        }
    }
    mean = Source.from_fields(name, fields, line=3).get_value("mean")
    assert mean.filters == {
        "metric": "hemoglobin_mean_disparities",
        "sex": "female",
        "pregnant": "pregnant",
    }
    assert (mean.unit, mean.value, mean.file) == ("g/L", None, None)


def test_data_needs_are_typed(inputs_dir):
    # `consumption.sd` gives its own reason, and takes the other two from its group
    consumption = load(inputs_dir)["consumption.sd"]
    assert consumption.name == "consumption.sd"
    assert consumption.reason == "Survey SD rescaled to consumers with a constant CV"
    assert consumption.decider == "research team"
    assert str(consumption.date_of_decision) == "2026-10-02"
    assert consumption.compute_strategy.name == "consumer_sd"
    references = consumption.parameter_references
    assert {name: str(reference) for name, reference in references.items()} == {
        "share": "nfcms_2021.share",
        "mean": "nfcms_2021.mean",
        "survey_sd": "nfcms_2021.sd",
    }
    mean = references["mean"]
    assert (mean.source_name, mean.value_name, mean.line) == ("nfcms_2021", "mean", 36)
    assert consumption.line == 31
    assert consumption.get_source_value(mean).unit == "g/day"

    # A data need that is not in a group has all of its own fields
    fortifiability = load(inputs_dir)["fortifiability"]
    assert fortifiability.reason == "All wheat flour in Nigeria is industrially milled"
    assert fortifiability.decider == "research team"
    assert str(fortifiability.date_of_decision) == "2026-10-01"
    assert fortifiability.compute_strategy.name == "identity"
    assert fortifiability.line == 63
    value = fortifiability.parameter_references["value"]
    assert (value.source_name, value.value_name, str(value)) == (
        "assumed_all",
        None,
        "assumed_all",
    )


def test_committed_inputs_give_every_required_output(real_arms, tmp_path):
    """The inputs files under 0100_data_prep/inputs/ load and compute, with the extracts
    under 0100_data_prep/extracts/, for every arm that the real arm list makes active."""
    data_prep = REPO_ROOT / "0100_data_prep"
    required = outputs.get_required_output_files(real_arms)
    assert set(required) == {
        arm.get_file(scope) for arm in real_arms if arm.is_active() for scope in Scope
    }
    for inputs_file, output_files in required.items():
        paths = [tmp_path / output_file for output_file in output_files]
        compute.compute_data_needs(
            data_prep / "inputs", inputs_file, data_prep / "extracts", tmp_path, paths
        )
        missing = [path for path in paths if not path.is_file()]
        assert not missing, inputs_file


def test_shared_inputs_need_no_edit_when_an_arm_is_inactive(real_arms, monkeypatch):
    """With any one arm of the real arm list set to `none`, the committed shared files still
    load, and they give every output that the other active arms require."""
    data_prep = REPO_ROOT / "0100_data_prep"
    for inactive_arm in filter(Arm.is_active, real_arms):
        configured_arms = [
            dataclasses.replace(arm, run_through="none") if arm == inactive_arm else arm
            for arm in real_arms
        ]
        monkeypatch.setattr(arms, "get_configured_arms", lambda: configured_arms)
        required = outputs.get_required_output_files(configured_arms)
        assert inactive_arm.file not in required
        for inputs_file, output_files in required.items():
            # The file of an arm does not depend on the other arms
            if Scope.from_path(inputs_file) == Scope.ARM:
                continue
            needs = load_inputs(data_prep / "inputs", inputs_file, data_prep / "extracts")
            given = {layout.get_output_file(name, inputs_file) for name in needs}
            assert set(output_files) <= given, (inactive_arm, inputs_file)


def test_data_need_of_an_inactive_arm_is_allowed_but_not_required(inputs_dir):
    """`global.yaml` can keep the data need of a vehicle that only an inactive arm uses, and
    can leave it out. A name that no arm gives is still an error."""
    inactive_rice = Arm("nigeria", "rice", ("iron",), ("intervention",), run_through="none")
    path = inputs_dir / "global.yaml"
    assert set(load(inputs_dir, "global.yaml", (NIGERIA_WHEAT, inactive_rice))) == {
        "wheat_hb_effect"
    }
    text = path.read_text()
    assert text.count("wheat_hb_effect:") == 1
    rice_need = text[text.index("wheat_hb_effect:") :].replace("wheat_hb", "rice_hb")
    path.write_text(f"{text}\n{rice_need}")
    assert set(load(inputs_dir, "global.yaml", (NIGERIA_WHEAT, inactive_rice))) == {
        "wheat_hb_effect",
        "rice_hb_effect",
    }
    with pytest.raises(InputError, match="unknown data need 'rice_hb_effect'"):
        load(inputs_dir, "global.yaml", (NIGERIA_WHEAT,))
