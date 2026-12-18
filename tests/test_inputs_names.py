"""Tests of how a data need's name is derived from its kind, fortificant and vehicle."""

import pytest

from lsff_utils.data_prep.inputs import (
    Arm,
    DataNeed,
    DataNeedGroup,
    DataNeedGroupKind,
    DataNeedKind,
    InputError,
    parser,
)
from lsff_utils.data_prep.inputs.layout import Scope
from lsff_utils.data_prep.inputs.parser import FilledKind
from tests.conftest import NIGERIA_WHEAT, TEST_KINDS, load

WHEAT = "nigeria/wheat.yaml"
NIGERIA_MAIZE = Arm("nigeria", "maize", ("iron",), ("intervention",))

CONSUMPTION = DataNeedGroupKind(name="consumption")
INTERVENTION = DataNeedGroupKind(name="{fortificant}_intervention")

FORTIFIABILITY = DataNeedKind(short_name="fortifiability", unit="proportion")
BASELINE_COVERAGE = DataNeedKind(
    short_name="{fortificant}_baseline_coverage", unit="proportion"
)
HB_EFFECT = DataNeedKind(short_name="{vehicle}_hb_effect", _scope=Scope.GLOBAL, unit="g/L")
BW_EFFECT = DataNeedKind(
    short_name="bw_effect", _scope=Scope.GLOBAL, unit="g/(mg/person-day)"
)
SHARE = DataNeedKind(short_name="share", group_kind=CONSUMPTION, unit="proportion")
COVERAGE = DataNeedKind(short_name="coverage", group_kind=INTERVENTION, unit="proportion")
DOSE = DataNeedKind(short_name="{fortificant}_dose", group_kind=INTERVENTION, unit="mcg/g")


def _build_need(kind, group_name=None, **values):
    """A data need of `kind`, built with `DataNeed.from_fields`.

    `group_name` is the filled-in name of the group, for a kind in a group. `values` can
    give `fortificant` and `vehicle`.
    """
    need_fields = {
        "reason": "Assumed",
        "decider": "research team",
        "date_of_decision": "2026-10-02",
        "compute_strategy": "identity",
        "parameters": {"value": "assumed_all"},
    }
    group = None
    if kind.group_kind is not None:
        group = DataNeedGroup.from_fields(
            name=group_name, fields={}, sources={}, path=WHEAT, line=1
        )
    return DataNeed.from_fields(
        kind=kind,
        fields=need_fields,
        # A data need in a group reads its sources from the group
        sources=None if group is not None else {},
        path=WHEAT,
        line=2,
        group=group,
        **values,
    )


# The placeholders of a kind


@pytest.mark.parametrize(
    "kind, placeholders",
    [
        pytest.param(FORTIFIABILITY, frozenset(), id="no_placeholder"),
        pytest.param(BASELINE_COVERAGE, frozenset({"fortificant"}), id="fortificant"),
        pytest.param(HB_EFFECT, frozenset({"vehicle"}), id="vehicle"),
    ],
)
def test_kind_placeholders_are_the_placeholders_in_its_name(kind, placeholders):
    """`fortifiability` has no placeholders, `{fortificant}_baseline_coverage` has
    `fortificant`, and `{vehicle}_hb_effect` has `vehicle`."""
    assert kind.placeholders == placeholders
    assert isinstance(kind.placeholders, frozenset)


def test_kind_in_a_group_has_the_placeholders_of_its_group_kind():
    """`coverage` of the group kind `{fortificant}_intervention` has the placeholder
    `fortificant`."""
    assert COVERAGE.short_name == "coverage"
    assert COVERAGE.placeholders == frozenset({"fortificant"})


# The filled-in kinds of an arm


def test_fill_kind_of_a_kind_with_no_placeholder():
    """`fortifiability` gives one name for an arm, with no fortificant and no vehicle."""
    filled_kinds = parser.fill_kind(FORTIFIABILITY, NIGERIA_WHEAT)
    assert filled_kinds == [FilledKind(FORTIFIABILITY, None, None)]
    assert filled_kinds[0].group_name is None
    assert filled_kinds[0].short_name == "fortifiability"


def test_fill_kind_of_a_fortificant_kind():
    """`{fortificant}_baseline_coverage` gives one name for each fortificant of the arm,
    each with its fortificant and no vehicle."""
    assert set(NIGERIA_WHEAT.fortificants) == {"iron", "folate"}
    filled_kinds = parser.fill_kind(BASELINE_COVERAGE, NIGERIA_WHEAT)
    assert len(filled_kinds) == 2
    assert {filled_kind.short_name: filled_kind for filled_kind in filled_kinds} == {
        "iron_baseline_coverage": FilledKind(BASELINE_COVERAGE, "iron", None),
        "folate_baseline_coverage": FilledKind(BASELINE_COVERAGE, "folate", None),
    }


def test_fill_kind_of_a_vehicle_kind():
    """`{vehicle}_hb_effect` gives one name for an arm, with the arm's vehicle and no
    fortificant."""
    filled_kinds = parser.fill_kind(HB_EFFECT, NIGERIA_WHEAT)
    assert filled_kinds == [FilledKind(HB_EFFECT, None, "wheat")]
    assert filled_kinds[0].short_name == "wheat_hb_effect"
    # The vehicle is the one of the given arm
    maize_filled_kinds = parser.fill_kind(HB_EFFECT, NIGERIA_MAIZE)
    assert maize_filled_kinds == [FilledKind(HB_EFFECT, None, "maize")]
    assert maize_filled_kinds[0].short_name == "maize_hb_effect"


def test_fill_kind_of_a_kind_in_a_group():
    """`share` of `consumption` gives the group name and the short name, with no
    fortificant and no vehicle."""
    filled_kinds = parser.fill_kind(SHARE, NIGERIA_WHEAT)
    assert filled_kinds == [FilledKind(SHARE, None, None)]
    assert filled_kinds[0].group_name == "consumption"
    assert filled_kinds[0].short_name == "share"


def test_allowed_data_need_keeps_the_fortificant_and_the_vehicle():
    """Each allowed data need of a file holds the fortificant and the vehicle that fill
    its name."""
    kinds = [*TEST_KINDS, DOSE]
    allowed_contents_by_path = parser._build_allowed_contents(kinds, [NIGERIA_WHEAT])
    arm_contents = allowed_contents_by_path[WHEAT]
    global_contents = allowed_contents_by_path[NIGERIA_WHEAT.get_file(Scope.GLOBAL)]

    def get_values(allowed_data_need):
        filled_kind = allowed_data_need.filled_kind
        return (filled_kind.fortificant, filled_kind.vehicle)

    assert get_values(arm_contents.data_needs["fortifiability"]) == (None, None)
    for fortificant in ("iron", "folate"):
        name = f"{fortificant}_baseline_concentration"
        assert get_values(arm_contents.data_needs[name]) == (fortificant, None), name
    assert get_values(global_contents.data_needs["wheat_hb_effect"]) == (None, "wheat")
    # A data need in a group
    for short_name, allowed_data_need in arm_contents.groups["consumption"].items():
        assert get_values(allowed_data_need) == (None, None), short_name
    # The fortificant fills the name of the group and the short name
    for fortificant in ("iron", "folate"):
        allowed_data_needs = arm_contents.groups[f"{fortificant}_intervention"]
        assert set(allowed_data_needs) == {f"{fortificant}_dose"}
        allowed_data_need = allowed_data_needs[f"{fortificant}_dose"]
        assert get_values(allowed_data_need) == (fortificant, None), fortificant


def test_arms_that_share_the_global_file_keep_their_own_vehicles():
    """For a wheat arm and a maize arm, `global.yaml` allows `wheat_hb_effect` with the
    vehicle `wheat`, `maize_hb_effect` with the vehicle `maize`, and one `bw_effect` with
    no vehicle."""
    arms = [NIGERIA_WHEAT, NIGERIA_MAIZE]
    path = NIGERIA_WHEAT.get_file(Scope.GLOBAL)
    assert NIGERIA_MAIZE.get_file(Scope.GLOBAL) == path

    allowed_contents = parser._build_allowed_contents([HB_EFFECT, BW_EFFECT], arms)[path]

    data_needs = allowed_contents.data_needs
    assert set(data_needs) == {"wheat_hb_effect", "maize_hb_effect", "bw_effect"}
    assert allowed_contents.groups == {}
    for vehicle in ("wheat", "maize"):
        filled_kind = data_needs[f"{vehicle}_hb_effect"].filled_kind
        assert filled_kind == FilledKind(HB_EFFECT, None, vehicle)
    assert data_needs["bw_effect"].filled_kind == FilledKind(BW_EFFECT, None, None)


# The name of a data need


def test_data_need_of_a_kind_with_no_placeholder_has_the_name_of_its_kind():
    """A data need of `fortifiability` built with no fortificant and no vehicle has the
    name `fortifiability`."""
    need = _build_need(FORTIFIABILITY)
    assert need.fortificant is None
    assert need.vehicle is None
    assert need.name == "fortifiability"


def test_data_need_of_a_fortificant_kind_has_its_fortificant_in_its_name():
    """A data need of `{fortificant}_baseline_coverage` built with the fortificant `iron`
    has the name `iron_baseline_coverage`."""
    need = _build_need(BASELINE_COVERAGE, fortificant="iron")
    assert need.fortificant == "iron"
    assert need.vehicle is None
    assert need.name == "iron_baseline_coverage"


def test_data_need_of_a_vehicle_kind_has_its_vehicle_in_its_name():
    """A data need of `{vehicle}_hb_effect` built with the vehicle `wheat` has the name
    `wheat_hb_effect`."""
    need = _build_need(HB_EFFECT, vehicle="wheat")
    assert need.fortificant is None
    assert need.vehicle == "wheat"
    assert need.name == "wheat_hb_effect"


def test_data_need_in_a_group_has_its_full_name():
    """A data need of `share` of `consumption` has the name `consumption.share`."""
    need = _build_need(SHARE, group_name="consumption")
    assert need.name == "consumption.share"


def test_placeholder_in_a_group_kind_and_its_kind_gets_the_one_fortificant():
    """A data need of `{fortificant}_dose` of `{fortificant}_intervention` built with the
    fortificant `iron` has the name `iron_intervention.iron_dose`."""
    need = _build_need(DOSE, group_name="iron_intervention", fortificant="iron")
    assert need.name == "iron_intervention.iron_dose"


def test_data_need_name_cannot_be_set():
    """Assigning to the name of a data need raises AttributeError."""
    need = _build_need(FORTIFIABILITY)
    with pytest.raises(AttributeError):
        need.name = "consumption"
    assert need.name == "fortifiability"


@pytest.mark.parametrize(
    "kind, placeholder",
    [
        pytest.param(BASELINE_COVERAGE, "fortificant", id="fortificant"),
        pytest.param(HB_EFFECT, "vehicle", id="vehicle"),
    ],
)
def test_data_need_is_not_built_without_a_value_for_a_placeholder(kind, placeholder):
    """Building a data need raises ValueError if its kind's name has `{fortificant}` and
    no fortificant is given, or has `{vehicle}` and no vehicle is given."""
    with pytest.raises(ValueError, match=placeholder) as error:
        _build_need(kind)
    # This is an error in the code, not a problem in the inputs
    assert not isinstance(error.value, InputError)


@pytest.mark.parametrize(
    "kind, values, placeholder",
    [
        pytest.param(
            FORTIFIABILITY, {"fortificant": "iron"}, "fortificant", id="fortificant"
        ),
        pytest.param(FORTIFIABILITY, {"vehicle": "wheat"}, "vehicle", id="vehicle"),
        pytest.param(
            BASELINE_COVERAGE,
            {"fortificant": "iron", "vehicle": "wheat"},
            "vehicle",
            id="vehicle_of_a_fortificant_kind",
        ),
        pytest.param(
            HB_EFFECT,
            {"fortificant": "iron", "vehicle": "wheat"},
            "fortificant",
            id="fortificant_of_a_vehicle_kind",
        ),
    ],
)
def test_data_need_is_not_built_with_a_value_for_no_placeholder(kind, values, placeholder):
    """Building a data need raises ValueError if a fortificant or a vehicle is given and
    its kind's name does not have that placeholder."""
    with pytest.raises(ValueError, match=placeholder) as error:
        _build_need(kind, **values)
    # This is an error in the code, not a problem in the inputs
    assert not isinstance(error.value, InputError)


# Loading


@pytest.mark.parametrize(
    "name, fortificant, vehicle",
    [
        ("fortifiability", None, None),
        ("consumption.share", None, None),
        ("iron_baseline_concentration", "iron", None),
        ("wheat_hb_effect", None, "wheat"),
    ],
)
def test_loaded_data_need_has_its_fortificant_and_its_vehicle(
    inputs_dir, name, fortificant, vehicle
):
    """In the sample inputs, `fortifiability` and `consumption.share` have neither,
    `iron_baseline_concentration` has the fortificant `iron` and no vehicle, and
    `wheat_hb_effect` has the vehicle `wheat` and no fortificant."""
    need = load(inputs_dir)[("nigeria", "wheat")][name]
    assert need.fortificant == fortificant
    assert need.vehicle == vehicle


def test_name_of_every_loaded_data_need_is_its_key(inputs_dir):
    """Every data need loaded from the sample inputs has a name equal to the key that
    `load` returns it under."""
    arm = load(inputs_dir)[("nigeria", "wheat")]
    # Names with no placeholder, with each placeholder, and in a group
    assert {
        "fortifiability",
        "consumption.share",
        "u5_consumption.sd",
        "iron_baseline_concentration",
        "folate_baseline_concentration",
        "wheat_hb_effect",
    } <= set(arm)
    for key in arm:
        assert arm[key].name == key
