"""Tests of data need groups in the YAML inputs.

A group is a top-level key that holds `sources` and `data_needs`. Each data need under
`data_needs` has its own compute strategy and parameters, and uses the sources of the
group. The sample arm file holds the group `consumption`.
"""

import re

import pandas as pd
import pytest

from lsff_utils.data_prep.inputs import (
    Arm,
    DataNeed,
    DataNeedGroup,
    DataNeedGroupKind,
    DataNeedKind,
    InputError,
    data_need,
    fields,
    parser,
    schema,
)
from lsff_utils.data_prep.inputs.errors import ProblemCollector
from lsff_utils.data_prep.inputs.layout import Scope
from lsff_utils.data_prep.strategies import StrategyRegistry
from tests.conftest import (
    NIGERIA_WHEAT,
    TEST_KINDS,
    edit,
    load,
    load_error,
    use_sample_strategies,
)

with use_sample_strategies():
    SAMPLE_STRATEGIES = StrategyRegistry()

WHEAT = "nigeria/wheat.yaml"
FULL_NAMES = ("consumption.share", "consumption.mean", "consumption.sd")
GROUP_DECISION = {
    "reason": "NFCMS share and mean; NFCMS SD applied to consumers",
    "decider": "research team",
    "date_of_decision": "2026-10-02",
}
"""The decision fields of the group `consumption` in the sample arm file."""
GROUP_DECISION_LINES = "".join(
    f"  {field}: {value}\n" for field, value in GROUP_DECISION.items()
)
SD_REASON = "Survey SD rescaled to consumers with a constant CV"
"""The reason that `consumption.sd` gives in the sample arm file."""
SD_REFERENCE = "        survey_sd: nfcms_2021.sd\n"
"""The line of the parameter `survey_sd` of `consumption.sd` in the sample arm file."""
MEDIAN_REFERENCE = "        survey_sd: nfcms_2021.median\n"
"""The same line with a reference to a value that the source does not have."""

# The content of the three CSV files of the source `nfcms_2021`, by wealth quintile. The
# files also hold a `total` row, which the resolve stage leaves out
SHARE_PERCENT = {"1": 19.1, "2": 25.3, "3": 30.5, "4": 33.3, "5": 35.3}
MEAN = {"1": 16.1, "2": 23.4, "3": 38.2, "4": 49.3, "5": 62.4}
SURVEY_SD = {"1": 13.26, "2": 18.96, "3": 27.48, "4": 31.33, "5": 32.96}

PLAIN_CONSUMPTION = """\
consumption:
  reason: NFCMS share and mean
  decider: research team
  date_of_decision: 2026-10-02
  compute_strategy: consumer_sd
  parameters:
    share: nfcms_2021.share
    mean: nfcms_2021.mean
    survey_sd: nfcms_2021.sd
  sources:
    nfcms_2021:
      citation: NFCMS 2021, Tables 146 and 147
      values:
        share: {file: nigeria_wheat_share.csv, units: "%"}
        mean: {file: nigeria_wheat_mean.csv, units: g/day}
        sd: {file: nigeria_wheat_sd.csv, units: g/day}

"""
"""The key `consumption` written as a data need that is not a group."""


@pytest.fixture
def wheat(inputs_dir):
    """The sample arm file with two lines added at its start.

    The group `consumption` is then at line 3, so a problem at the group's line differs
    from a problem at line 1.
    """
    path = inputs_dir / WHEAT
    path.write_text("# Sample inputs\n\n" + path.read_text())
    return path


def _get_line(path, line_text, occurrence=1):
    """The 1-based line of the given occurrence of a line that equals `line_text`.

    `line_of` matches a part of a line. The short names of the group are also value names
    of its source, so these tests match the whole line, with its indent.
    """
    lines = [
        number
        for number, line in enumerate(path.read_text().splitlines(), 1)
        if line == line_text
    ]
    assert len(lines) >= occurrence, f"{line_text!r} is not a line of {path}"
    return lines[occurrence - 1]


def _replace_between(path, start, end, new=""):
    """Replace the text from the first `start` up to the next `end` with `new`."""
    text = path.read_text()
    start_index = text.index(start)
    end_index = text.index(end, start_index + len(start))
    path.write_text(text[:start_index] + new + text[end_index:])


def _append(path, text):
    path.write_text(path.read_text() + text)


def _get_problems(inputs_dir):
    """Each problem of the InputError from loading `inputs_dir`, as `<path>:<line>: ...`."""
    return load_error(inputs_dir).splitlines()


def _make_problem(line, message, path=WHEAT):
    """A problem as the InputError gives it."""
    return f"{path}:{line}: {message}"


def _remove_group_sources(path):
    _replace_between(path, "  sources:\n", "  data_needs:\n")


def _remove_group_data_needs(path):
    # The empty line before `u5_consumption` stays
    _replace_between(path, "  data_needs:\n", "\nu5_consumption:")


def _replace_group(path, new):
    _replace_between(path, "consumption:\n", "u5_consumption:", new)


def _sort_by_quintile(table):
    return table.sort_values("wealth_quintile").reset_index(drop=True)


def _get_values_by_quintile(table):
    return dict(zip(table["wealth_quintile"], table["value"]))


# Kinds

CONSUMPTION = DataNeedGroupKind(name="consumption")


def _make_kind(short_name, group_kind=CONSUMPTION, **fields):
    """A kind in a group, with a default unit."""
    return DataNeedKind(
        short_name=short_name, group_kind=group_kind, **{"unit": "g/day", **fields}
    )


def test_kind_in_a_group_holds_its_group_kind_and_has_its_full_name():
    """`share` of `consumption` holds the group kind and has the name
    `consumption.share`."""
    share = _make_kind("share")
    assert share.group_kind is CONSUMPTION
    assert (share.short_name, share.name) == ("share", "consumption.share")


def test_kind_that_is_not_in_a_group_has_its_short_name_as_its_name():
    """`fortifiability` has no group kind, and its name is its short name."""
    kind = DataNeedKind(short_name="fortifiability", unit="proportion")
    assert kind.group_kind is None
    assert kind.name == kind.short_name == "fortifiability"


@pytest.mark.parametrize("scope", list(Scope))
def test_kind_in_a_group_has_the_scope_of_its_group_kind(scope):
    """A kind in a group has the group kind's scope, so one file holds the group."""
    group_kind = DataNeedGroupKind(name="consumption", scope=scope)
    assert _make_kind("share", group_kind).scope == scope


def test_group_kind_has_the_arm_scope_if_it_gives_none():
    """A group kind that gives no scope has the `arm` scope."""
    assert CONSUMPTION.scope == Scope.ARM


@pytest.mark.parametrize("scope", list(Scope))
def test_kind_in_a_group_that_gives_a_scope_is_an_error(scope):
    """Making a kind raises ValueError if it is in a group and gives a scope, even the
    scope of its group kind."""
    with pytest.raises(ValueError, match=re.escape("consumption.share")):
        _make_kind("share", _scope=scope)


def test_kind_that_is_not_in_a_group_has_its_own_scope():
    """A kind that is not in a group has the scope that it gives, and the `arm` scope if
    it gives none."""
    kind = DataNeedKind(short_name="bw_effect", _scope=Scope.GLOBAL, unit="g/L")
    assert kind.scope == Scope.GLOBAL
    assert DataNeedKind(short_name="fortifiability", unit="proportion").scope == Scope.ARM


@pytest.mark.parametrize("short_name", ["consumption.share", "a.b.c", "."])
def test_kind_name_with_a_dot_is_an_error(short_name):
    """Making a kind raises ValueError if its short name has a dot."""
    with pytest.raises(ValueError, match=re.escape(f"'{short_name}'")):
        DataNeedKind(short_name=short_name, unit="proportion")
    with pytest.raises(ValueError, match=re.escape(f"'{short_name}'")):
        _make_kind(short_name)


def test_group_kind_name_with_a_dot_is_an_error():
    """Making a group kind raises ValueError if its name has a dot."""
    with pytest.raises(ValueError, match=re.escape("'wheat.consumption'")):
        DataNeedGroupKind(name="wheat.consumption")


def _check_kinds_do_not_fit(kinds):
    """Check that `check_kinds` raises ValueError, and return the message."""
    with pytest.raises(ValueError) as error:
        data_need.check_kinds(kinds)
    # The YAML files cannot cause this error
    assert not isinstance(error.value, InputError)
    return str(error.value)


@pytest.mark.parametrize("order", [1, -1], ids=["data_need_first", "group_first"])
def test_name_that_is_a_group_and_a_data_need_is_an_error(order):
    """Checking the kinds raises ValueError for the kind `consumption` with a
    kind of the group kind `consumption`."""
    kinds = [DataNeedKind(short_name="consumption", unit="g/day"), _make_kind("share")]
    assert "'consumption'" in _check_kinds_do_not_fit(kinds[::order])


@pytest.mark.parametrize(
    "make_kind",
    [
        lambda: DataNeedKind(short_name="fortifiability", unit="proportion"),
        lambda: _make_kind("share"),
    ],
    ids=["not_in_a_group", "in_a_group"],
)
def test_two_kinds_of_one_name_are_an_error(make_kind):
    """Checking the kinds raises ValueError if two kinds have the same name."""
    kinds = [make_kind(), make_kind()]
    assert f"'{kinds[0].name}'" in _check_kinds_do_not_fit(kinds)


def test_two_group_kinds_of_one_name_are_an_error():
    """Checking the kinds raises ValueError if two group kinds have the same name
    and different scopes."""
    other = DataNeedGroupKind(name="consumption", scope=Scope.GLOBAL)
    message = _check_kinds_do_not_fit([_make_kind("share"), _make_kind("mean", other)])
    assert "'consumption'" in message
    # The message shows how the two group kinds differ
    assert "arm" in message and "global" in message

    # Two equal group kinds are one group kind
    equal = DataNeedGroupKind(name="consumption")
    kinds = [_make_kind("share"), _make_kind("mean", equal)]
    data_need.check_kinds(kinds)
    groups = parser._build_allowed_contents(kinds, [NIGERIA_WHEAT])[WHEAT].groups
    assert set(groups) == {"consumption"}
    assert set(groups["consumption"]) == {"share", "mean"}


def test_kinds_that_do_not_fit_are_an_error_where_kinds_are_used():
    """Building the allowed names and building the schemas each raise ValueError for kinds
    that do not fit together."""
    kinds = [_make_kind("share"), _make_kind("share")]
    with pytest.raises(ValueError, match=re.escape("'consumption.share'")):
        parser._build_allowed_contents(kinds, [NIGERIA_WHEAT])
    with pytest.raises(ValueError, match=re.escape("'consumption.share'")):
        schema.build_schemas(kinds, [NIGERIA_WHEAT], ["identity"])


def test_two_group_kinds_can_have_kinds_of_one_short_name():
    """`consumption.mean` and `u5_consumption.mean` are two data needs."""
    u5_consumption = DataNeedGroupKind(name="u5_consumption")
    kinds = [_make_kind("mean"), _make_kind("mean", u5_consumption)]
    groups = parser._build_allowed_contents(kinds, [NIGERIA_WHEAT])[WHEAT].groups
    assert set(groups) == {"consumption", "u5_consumption"}
    assert set(groups["consumption"]) == {"mean"}
    assert set(groups["u5_consumption"]) == {"mean"}


# Arms


@pytest.mark.parametrize(
    "vehicle, fortificants, value",
    [
        pytest.param("wheat", ("iron", "vitamin.a"), "vitamin.a", id="fortificant"),
        pytest.param("wheat.flour", ("iron",), "wheat.flour", id="vehicle"),
    ],
)
def test_arm_value_with_a_dot_is_an_error(vehicle, fortificants, value):
    """Making an arm raises ValueError if its vehicle or a fortificant has a dot."""
    with pytest.raises(ValueError, match=re.escape(f"'{value}'")) as error:
        Arm("nigeria", vehicle, fortificants, ("intervention",))
    assert "nigeria" in str(error.value)


# Allowed names


def test_allowed_contents_hold_the_data_needs_of_a_group_by_short_name():
    """An arm file allows `share` in the group `consumption`, each with its kind."""
    allowed_contents = parser._build_allowed_contents(TEST_KINDS, [NIGERIA_WHEAT])[WHEAT]
    kind_by_name = {kind.name: kind for kind in TEST_KINDS}
    allowed_data_needs = allowed_contents.groups["consumption"]
    assert {f"consumption.{short_name}" for short_name in allowed_data_needs} == set(
        FULL_NAMES
    )
    for short_name, allowed_data_need in allowed_data_needs.items():
        assert allowed_data_need.kind is kind_by_name[f"consumption.{short_name}"]
        assert allowed_data_need.requiring_arms == [NIGERIA_WHEAT], short_name
    # A group, a short name and a full name are not data needs outside a group
    assert "consumption" not in allowed_contents.data_needs
    assert not {"share", "mean", "sd"} & set(allowed_contents.data_needs)
    assert not set(FULL_NAMES) & set(allowed_contents.data_needs)
    # A data need that is not in a group is not in `groups`
    assert "fortifiability" in allowed_contents.data_needs
    assert "fortifiability" not in allowed_contents.groups


def test_group_name_with_a_placeholder_is_filled_in_for_each_fortificant():
    """`coverage` of `{fortificant}_intervention` gives one group for each fortificant."""
    group_kind = DataNeedGroupKind(name="{fortificant}_intervention")
    kind = _make_kind("coverage", group_kind, unit="proportion", varies_by_scenario=True)
    assert kind.name == "{fortificant}_intervention.coverage"
    assert set(NIGERIA_WHEAT.fortificants) == {"iron", "folate"}

    allowed_contents = parser._build_allowed_contents([kind], [NIGERIA_WHEAT])[WHEAT]

    assert allowed_contents.data_needs == {}
    # The group name is filled in
    assert set(allowed_contents.groups) == {"iron_intervention", "folate_intervention"}
    for allowed_data_needs in allowed_contents.groups.values():
        assert set(allowed_data_needs) == {"coverage"}
        assert allowed_data_needs["coverage"].kind is kind


def test_placeholder_in_a_group_kind_and_its_kind_gets_one_value():
    """`{fortificant}_dose` of `{fortificant}_intervention` gives `iron_intervention.iron_dose`
    and never `iron_intervention.folate_dose`."""
    group_kind = DataNeedGroupKind(name="{fortificant}_intervention")
    kind = _make_kind("{fortificant}_dose", group_kind, unit="mcg/g")
    names = parser.get_names_for_arm(kind, NIGERIA_WHEAT)
    assert sorted(names) == [
        ("folate_intervention", "folate_dose"),
        ("iron_intervention", "iron_dose"),
    ]


def test_real_kinds_fit_together():
    """Building the allowed names from `DATA_NEED_KINDS` raises no error."""
    allowed_contents_by_path = parser._build_allowed_contents(
        data_need.DATA_NEED_KINDS, [NIGERIA_WHEAT]
    )
    # The real kinds hold a group kind
    group_kinds = [kind.group_kind for kind in data_need.DATA_NEED_KINDS if kind.group_kind]
    assert "consumption" in {group_kind.name for group_kind in group_kinds}
    allowed_data_needs = allowed_contents_by_path[WHEAT].groups["consumption"]
    for name in FULL_NAMES:
        assert name.removeprefix("consumption.") in allowed_data_needs, name
    assert "consumption" not in allowed_contents_by_path[WHEAT].data_needs


# Loading a group


def test_group_loads_one_data_need_for_each_entry(inputs_dir):
    """The sample arm file gives `consumption.share`, `consumption.mean` and
    `consumption.sd`, and no entry named `consumption`."""
    arm = load(inputs_dir)[("nigeria", "wheat")]
    assert set(arm) == {
        *FULL_NAMES,
        "u5_consumption.mean",
        "u5_consumption.sd",
        "fortifiability",
        "iron_baseline_concentration",
        "folate_baseline_concentration",
        "wheat_hb_effect",
        "wealth_quintile_probabilities",
        "birth_weight_disparities",
        "hemoglobin_pregnant.mean",
        "hemoglobin_pregnant.sd",
        "hemoglobin_not_pregnant.mean",
        "hemoglobin_not_pregnant.sd",
    }
    assert "consumption" not in arm
    assert not {"share", "mean", "sd"} & set(arm)


@pytest.mark.parametrize(
    "short_name, unit", [("share", "proportion"), ("mean", "g/day"), ("sd", "g/day")]
)
def test_data_need_in_a_group_has_its_full_name_and_its_kind(inputs_dir, short_name, unit):
    """A loaded data need of a group has its full name, its own kind, the path of the
    file and the line of its key under `data_needs`."""
    name = f"consumption.{short_name}"
    need = load(inputs_dir)[("nigeria", "wheat")][name]
    assert need.name == name
    assert need.kind.short_name == short_name
    assert need.kind.name == name
    assert need.kind.unit == unit
    assert need.path == WHEAT
    assert need.line == _get_line(inputs_dir / WHEAT, f"    {short_name}:")
    # The group is at line 1, so the line is not the line of the group
    assert need.line > 1


def test_each_data_need_has_its_own_compute_strategy_and_parameters(inputs_dir):
    """The data needs of one group name different strategies and parameters."""
    arm = load(inputs_dir)[("nigeria", "wheat")]
    expected = {
        "consumption.share": ("consumer_share", {"share": "nfcms_2021.share"}),
        "consumption.mean": ("identity", {"value": "nfcms_2021.mean"}),
        "consumption.sd": (
            "consumer_sd",
            {
                "share": "nfcms_2021.share",
                "mean": "nfcms_2021.mean",
                "survey_sd": "nfcms_2021.sd",
            },
        ),
    }
    for name, (strategy_name, references) in expected.items():
        need = arm[name]
        assert need.compute_strategy == strategy_name, name
        actual = {
            parameter: str(reference)
            for parameter, reference in need.parameter_references.items()
        }
        assert actual == references, name
        assert set(need.parameters) == set(references), name

    # The line of a reference is the line of the parameter of that data need
    path = inputs_dir / WHEAT
    mean_of_sd = arm["consumption.sd"].parameter_references["mean"]
    assert mean_of_sd.line == _get_line(path, "        mean: nfcms_2021.mean")
    value_of_mean = arm["consumption.mean"].parameter_references["value"]
    assert value_of_mean.line == _get_line(path, "        value: nfcms_2021.mean")


def test_data_needs_of_a_group_share_its_sources(inputs_dir):
    """Every data need of a group has the sources of the group."""
    arm = load(inputs_dir)[("nigeria", "wheat")]
    path = inputs_dir / WHEAT
    first = arm[FULL_NAMES[0]]
    for name in FULL_NAMES:
        sources = arm[name].sources
        # Every source of the group, also the one that no parameter names
        assert list(sources) == ["nfcms_2021", "other_survey"], name
        assert sources == first.sources, name

    nfcms = first.sources["nfcms_2021"]
    assert nfcms.citation == "NFCMS 2021, Tables 146 and 147"
    assert nfcms.line == _get_line(path, "    nfcms_2021:")
    assert nfcms.value_names == ["share", "mean", "sd"]
    share = nfcms.get_value("share")
    assert (share.file, share.unit) == ("nigeria_wheat_share.csv", "%")
    assert share.line == _get_line(path, "        share:")
    other = first.sources["other_survey"].get_value()
    assert (other.value, other.unit) == (30.1, "g/day")


def test_data_needs_of_a_group_hold_one_group(inputs_dir):
    """Every data need of a group holds the same `DataNeedGroup`, which has the group's
    name, decision fields, sources, file and line."""
    arm = load(inputs_dir)[("nigeria", "wheat")]
    group = arm[FULL_NAMES[0]].group
    assert group.name == "consumption"
    assert group.reason == GROUP_DECISION["reason"]
    assert group.decider == GROUP_DECISION["decider"]
    assert str(group.date_of_decision) == GROUP_DECISION["date_of_decision"]
    assert list(group.sources) == ["nfcms_2021", "other_survey"]
    assert group.path == WHEAT
    assert group.line == _get_line(inputs_dir / WHEAT, "consumption:")
    for name in FULL_NAMES:
        need = arm[name]
        assert need.group is group, name
        # A data need in a group reads its sources from the group
        assert need.sources is group.sources, name

    # Another group of the file is another object
    assert arm["u5_consumption.mean"].group.name == "u5_consumption"
    assert arm["u5_consumption.mean"].group is arm["u5_consumption.sd"].group


def test_data_need_that_gives_a_decision_field_does_not_change_its_group(inputs_dir):
    """`consumption.sd` gives its own reason, and the group and the other data needs keep
    the reason of the group."""
    arm = load(inputs_dir)[("nigeria", "wheat")]
    sd = arm["consumption.sd"]
    assert sd.reason == SD_REASON
    assert sd.group.reason == GROUP_DECISION["reason"]
    assert sd.decider == sd.group.decider == GROUP_DECISION["decider"]
    assert arm["consumption.mean"].reason == GROUP_DECISION["reason"]


def test_data_need_that_is_not_in_a_group_has_no_group(inputs_dir):
    """`fortifiability` has no group, and gives its own decision fields and sources."""
    fortifiability = load(inputs_dir)[("nigeria", "wheat")]["fortifiability"]
    assert fortifiability.group is None
    assert fortifiability.reason == "All wheat flour in Nigeria is industrially milled"
    assert fortifiability.decider == "research team"
    assert str(fortifiability.date_of_decision) == "2026-10-01"
    assert list(fortifiability.sources) == ["assumed_all"]


def _make_need_fields(**changes):
    need_fields = {
        "reason": "Assumed",
        "decider": "research team",
        "date_of_decision": "2026-10-02",
        "compute_strategy": "identity",
        "parameters": {"value": "assumed_all"},
    }
    need_fields.update(changes)
    return {name: value for name, value in need_fields.items() if value is not None}


@pytest.mark.parametrize("field", ["reason", "decider", "date_of_decision"])
def test_data_need_is_not_built_without_a_decision_field(field):
    """Building a data need raises ValueError if neither it nor its group gives a decision
    field."""
    kind = _make_kind("mean")
    group = DataNeedGroup.from_fields(
        name="consumption",
        fields={name: "group value" for name in GROUP_DECISION if name != field},
        sources={},
        path=WHEAT,
        line=1,
    )
    arguments = dict(name="consumption.mean", kind=kind, sources=None, path=WHEAT, line=5)
    with pytest.raises(ValueError, match=field) as error:
        DataNeed.from_fields(
            fields=_make_need_fields(**{field: None}), group=group, **arguments
        )
    # This is an error in the code, not a problem in the inputs
    assert not isinstance(error.value, InputError)

    # The data need is built if it gives the field itself
    need = DataNeed.from_fields(fields=_make_need_fields(), group=group, **arguments)
    assert getattr(need, field) == _make_need_fields()[field]


@pytest.mark.parametrize("field", fields.DECISION_FIELDS)
def test_data_need_handles_each_decision_field_of_the_code(field):
    """A data need takes each field in `fields.DECISION_FIELDS` from its group, unless it
    gives the field itself. A new decision field that `DataNeed` or `DataNeedGroup` does
    not handle fails here."""
    group = DataNeedGroup.from_fields(
        name="consumption",
        fields={name: f"group {name}" for name in fields.DECISION_FIELDS},
        sources={},
        path=WHEAT,
        line=1,
    )
    arguments = dict(
        name="consumption.mean",
        kind=_make_kind("mean"),
        sources=None,
        path=WHEAT,
        line=5,
        group=group,
    )
    need_fields = {"compute_strategy": "identity", "parameters": {"value": "assumed_all"}}
    need = DataNeed.from_fields(fields=need_fields, **arguments)
    assert getattr(need, field) == f"group {field}"

    need = DataNeed.from_fields(fields={**need_fields, field: "own value"}, **arguments)
    assert getattr(need, field) == "own value"


def test_data_need_is_not_built_without_sources():
    """Building a data need raises ValueError if it has no sources and no group."""
    kind = DataNeedKind(short_name="fortifiability", unit="proportion")
    with pytest.raises(ValueError, match="sources"):
        DataNeed.from_fields(
            name="fortifiability",
            kind=kind,
            fields=_make_need_fields(),
            sources=None,
            path=WHEAT,
            line=1,
        )


def test_group_that_gives_no_decision_field_has_none(inputs_dir, wheat):
    """A group with no `decider` has None for it, and each data need gives its own."""
    # The first `decider` of the file is the one of the group `consumption`
    edit(wheat, "  decider: research team\n", "")
    for short_name in ("share", "mean", "sd"):
        # Add a `decider` on the line after the key of each data need
        lines = wheat.read_text().splitlines(keepends=True)
        lines.insert(_get_line(wheat, f"    {short_name}:"), "      decider: data team\n")
        wheat.write_text("".join(lines))
    arm = load(inputs_dir)[("nigeria", "wheat")]
    for name in FULL_NAMES:
        assert arm[name].group.decider is None, name
        assert arm[name].decider == "data team", name


@pytest.mark.parametrize("name", ["consumption.share", "consumption.mean"])
def test_data_need_takes_decision_fields_from_the_group(inputs_dir, name):
    """A data need with no decision fields gets the reason, decider and date of the
    group."""
    need = load(inputs_dir)[("nigeria", "wheat")][name]
    assert need.reason == GROUP_DECISION["reason"]
    assert need.decider == GROUP_DECISION["decider"]
    assert str(need.date_of_decision) == GROUP_DECISION["date_of_decision"]


@pytest.mark.parametrize(
    "field, value",
    [
        ("reason", "Mean checked against the survey report"),
        ("decider", "data team"),
        ("date_of_decision", "2026-11-05"),
    ],
)
def test_data_need_overrides_one_decision_field(inputs_dir, field, value):
    """A data need that gives one decision field keeps it. The group gives the other two."""
    arm = load(inputs_dir)[("nigeria", "wheat")]
    # `consumption.sd` gives its own reason in the sample arm file
    sd = arm["consumption.sd"]
    assert sd.reason == SD_REASON
    assert sd.decider == GROUP_DECISION["decider"]
    assert str(sd.date_of_decision) == GROUP_DECISION["date_of_decision"]

    # The same holds for each decision field, here given on `consumption.mean`
    edit(
        inputs_dir / WHEAT,
        "    mean:\n      compute_strategy: identity\n",
        f"    mean:\n      {field}: {value}\n      compute_strategy: identity\n",
    )
    arm = load(inputs_dir)[("nigeria", "wheat")]
    expected = {**GROUP_DECISION, field: value}
    mean = arm["consumption.mean"]
    actual = {name: str(getattr(mean, name)) for name in GROUP_DECISION}
    assert actual == expected
    # The field of one data need does not change the other data needs of the group
    share = arm["consumption.share"]
    assert {name: str(getattr(share, name)) for name in GROUP_DECISION} == GROUP_DECISION


def test_group_with_no_decision_fields_loads_if_each_data_need_gives_them(inputs_dir):
    """A group can leave out the decision fields if every data need has all three."""
    path = inputs_dir / WHEAT
    edit(path, GROUP_DECISION_LINES, "")
    edit(
        path,
        "      compute_strategy: consumer_share\n",
        "      reason: Share from the survey\n"
        "      decider: first analyst\n"
        "      date_of_decision: 2026-11-01\n"
        "      compute_strategy: consumer_share\n",
    )
    edit(
        path,
        "    mean:\n      compute_strategy: identity\n",
        "    mean:\n"
        "      reason: Mean from the survey\n"
        "      decider: second analyst\n"
        "      date_of_decision: 2026-11-02\n"
        "      compute_strategy: identity\n",
    )
    # `consumption.sd` has its own reason already
    edit(
        path,
        "      compute_strategy: consumer_sd\n",
        "      decider: third analyst\n"
        "      date_of_decision: 2026-11-03\n"
        "      compute_strategy: consumer_sd\n",
    )

    arm = load(inputs_dir)[("nigeria", "wheat")]

    expected = {
        "consumption.share": ("Share from the survey", "first analyst", "2026-11-01"),
        "consumption.mean": ("Mean from the survey", "second analyst", "2026-11-02"),
        "consumption.sd": (SD_REASON, "third analyst", "2026-11-03"),
    }
    for name, decision in expected.items():
        need = arm[name]
        assert (need.reason, need.decider, str(need.date_of_decision)) == decision, name


def test_two_data_needs_resolve_the_same_source_value(inputs_dir):
    """Two data needs that reference one value of a source get equal tables and units."""
    arm = load(inputs_dir)[("nigeria", "wheat")]
    share = arm["consumption.share"].parameters
    mean = arm["consumption.mean"].parameters
    sd = arm["consumption.sd"].parameters
    pairs = [
        # `nfcms_2021.share`
        (share["share"], sd["share"]),
        # `nfcms_2021.mean`
        (mean["value"], sd["mean"]),
    ]
    for first, second in pairs:
        assert first.unit == second.unit
        pd.testing.assert_frame_equal(
            _sort_by_quintile(first.table), _sort_by_quintile(second.table)
        )
    # The values and the unit are those of the file, as written
    assert share["share"].unit == "%"
    assert _get_values_by_quintile(share["share"].table) == pytest.approx(SHARE_PERCENT)


def test_identity_data_need_in_a_group_resolves_its_value(inputs_dir):
    """A data need that uses identity takes the parameter `value` from a source of the
    group."""
    mean = load(inputs_dir)[("nigeria", "wheat")]["consumption.mean"]
    assert mean.compute_strategy == "identity"
    # The parameter name is `value`, not the short name `mean`
    assert set(mean.parameters) == {"value"}
    assert mean.parameters["value"].unit == "g/day"
    table = mean.parameters["value"].table
    assert _get_values_by_quintile(table) == pytest.approx(MEAN)

    result = SAMPLE_STRATEGIES.get_strategy("identity").call(mean.parameters)
    assert set(result["value_name"]) == {"value"}
    assert _get_values_by_quintile(result) == pytest.approx(MEAN)


def test_data_need_in_a_group_resolves_a_lookup_source_of_the_group(inputs_dir, wheat):
    """A data need in a group can take a parameter from a `gates_foundation` lookup source
    of the group."""
    text = wheat.read_text()
    lookup = (
        "    gates_foundation:\n      values:\n        coverage:\n"
        "          metric: coverage\n          units: proportion\n"
    )
    assert text.count("    other_survey:\n") == 1
    text = text.replace("    other_survey:\n", lookup + "    other_survey:\n")
    # Only the reference of `consumption.share`, which is the first one
    text = text.replace(
        "        share: nfcms_2021.share\n", "        share: gates_foundation.coverage\n", 1
    )
    wheat.write_text(text)

    share = load(inputs_dir)[("nigeria", "wheat")]["consumption.share"]
    assert share.group.sources["gates_foundation"].citation is None
    assert share.parameters["share"].unit == "proportion"
    assert _get_values_by_quintile(share.parameters["share"].table) == {
        "1": 0.4,
        "2": 0.5,
        "3": 0.5,
        "4": 0.6,
        "5": 0.7,
    }


def test_strategy_of_a_data_need_in_a_group_gives_the_expected_values(inputs_dir):
    """Calling the strategy of `consumption.sd` with its resolved parameters gives the
    expected SD for each wealth quintile."""
    sd = load(inputs_dir)[("nigeria", "wheat")]["consumption.sd"]
    strategy = SAMPLE_STRATEGIES.get_strategy(sd.compute_strategy)

    result = strategy.call(sd.parameters)

    expected = {}
    for quintile, share_percent in SHARE_PERCENT.items():
        # The file gives the share in `%`, and the strategy takes a proportion
        share = share_percent / 100
        cv = SURVEY_SD[quintile] / MEAN[quintile]
        consumer_mean = MEAN[quintile] / share
        variance = (
            share * (cv * consumer_mean) ** 2 + share * (1 - share) * consumer_mean**2
        )
        expected[quintile] = variance**0.5
    assert set(result["value_name"]) == {"value"}
    assert len(result) == len(expected)
    assert _get_values_by_quintile(result) == pytest.approx(expected)


def test_strategy_of_a_data_need_in_a_group_converts_its_unit(inputs_dir):
    """Calling the strategy of `consumption.share` gives the share as a proportion."""
    share = load(inputs_dir)[("nigeria", "wheat")]["consumption.share"]
    strategy = SAMPLE_STRATEGIES.get_strategy(share.compute_strategy)

    result = strategy.call(share.parameters)

    # The file gives the share in `%`, and the strategy takes a proportion
    expected = {
        quintile: share_percent / 100 for quintile, share_percent in SHARE_PERCENT.items()
    }
    assert set(result["value_name"]) == {"value"}
    assert len(result) == len(expected)
    assert _get_values_by_quintile(result) == pytest.approx(expected)


def test_data_need_outside_a_group_loads_as_before(inputs_dir):
    """`fortifiability` in the same file loads with its own sources."""
    fortifiability = load(inputs_dir)[("nigeria", "wheat")]["fortifiability"]
    assert fortifiability.name == "fortifiability"
    assert fortifiability.kind.name == "fortifiability"
    assert fortifiability.kind.group_kind is None
    assert fortifiability.reason == "All wheat flour in Nigeria is industrially milled"
    assert fortifiability.decider == "research team"
    assert str(fortifiability.date_of_decision) == "2026-10-01"
    assert fortifiability.compute_strategy == "identity"
    assert fortifiability.path == WHEAT
    assert fortifiability.line == _get_line(inputs_dir / WHEAT, "fortifiability:")
    # Its own sources, and not those of the group
    assert list(fortifiability.sources) == ["assumed_all"]
    assert fortifiability.sources["assumed_all"].citation == "Research team assumption"
    assert fortifiability.parameters["value"].unit == "proportion"
    assert fortifiability.parameters["value"].table["value"].tolist() == [1.0]


@pytest.mark.parametrize(
    "short_name, strategy_name, parameter_names",
    [("mean", "identity", {"value"}), ("sd", "u5_sd", {"mean", "sd"})],
)
def test_each_data_need_of_a_group_resolves_one_value(
    inputs_dir, short_name, strategy_name, parameter_names
):
    """`u5_consumption.mean` and `u5_consumption.sd` each resolve one value, whether the
    strategy takes one parameter or two."""
    arm = load(inputs_dir)[("nigeria", "wheat")]
    assert "u5_consumption" not in arm

    need = arm[f"u5_consumption.{short_name}"]
    assert need.kind.group_kind.name == "u5_consumption"
    assert need.kind.unit == "g/day"
    assert need.compute_strategy == strategy_name
    assert set(need.parameters) == parameter_names
    # Each data need of the group holds both sources of the group
    assert list(need.sources) == ["nfcms_u5_mean", "nfcms_u5_sd"]

    result = SAMPLE_STRATEGIES.get_strategy(need.compute_strategy).call(need.parameters)
    assert set(result["value_name"]) == {"value"}
    # One value for each sex and age group
    assert len(result) == 4


# Problems of a group


def test_group_that_is_not_a_mapping_is_reported(inputs_dir, wheat):
    """The problem is at the group's line and names the group."""
    _replace_group(wheat, "consumption: 5\n\n")
    group_line = _get_line(wheat, "consumption: 5")
    assert group_line == 3
    assert _get_problems(inputs_dir) == [
        _make_problem(group_line, "group 'consumption' must be a mapping of fields")
    ]


def test_group_without_sources_is_reported(inputs_dir, wheat):
    """The problem says the group is missing `sources`, at the group's line."""
    _remove_group_sources(wheat)
    group_line = _get_line(wheat, "consumption:")
    assert group_line == 3
    assert _get_problems(inputs_dir) == [
        _make_problem(group_line, "group 'consumption' is missing 'sources'")
    ]


def test_group_without_data_needs_is_reported(inputs_dir, wheat):
    """The problem says the group is missing `data_needs`, at the group's line."""
    _remove_group_data_needs(wheat)
    group_line = _get_line(wheat, "consumption:")
    assert group_line == 3
    assert _get_problems(inputs_dir) == [
        _make_problem(group_line, "group 'consumption' is missing 'data_needs'")
    ]


def test_group_with_empty_data_needs_is_reported(inputs_dir, wheat):
    """The problem says `data_needs` is empty, at the line of `data_needs`."""
    _write_empty_data_needs(wheat)
    # The required data needs of the group are not also reported as missing
    assert _get_problems(inputs_dir) == [
        _make_problem(
            _get_line(wheat, "  data_needs: {}"),
            "'data_needs' of group 'consumption' is empty; give at least one data need",
        )
    ]


def test_group_with_a_compute_strategy_is_reported(inputs_dir, wheat):
    """`compute_strategy` and `parameters` are unknown fields in a group."""
    edit(
        wheat,
        "  sources:\n",
        "  compute_strategy: identity\n"
        "  parameters:\n"
        "    value: nfcms_2021.mean\n"
        "  sources:\n",
    )
    # The first line of each text is the one added to the group, the first key of the file
    expected = [
        _make_problem(
            _get_line(wheat, "  compute_strategy: identity"),
            "unknown field 'compute_strategy' in group 'consumption'",
        ),
        _make_problem(
            _get_line(wheat, "  parameters:"),
            "unknown field 'parameters' in group 'consumption'",
        ),
    ]
    assert sorted(_get_problems(inputs_dir)) == sorted(expected)


def test_group_field_of_the_wrong_type_is_reported(inputs_dir, wheat):
    """A group `reason` that is not a string is reported at its line."""
    edit(wheat, f"  reason: {GROUP_DECISION['reason']}\n", "  reason: [1, 2]\n")
    assert _get_problems(inputs_dir) == [
        _make_problem(
            _get_line(wheat, "  reason: [1, 2]"),
            "'reason' of group 'consumption' must be a string",
        )
    ]


def test_group_written_as_a_data_need_is_reported(inputs_dir, wheat):
    """A group key that holds the fields of a plain data need is reported: its unknown
    fields and its missing `data_needs`."""
    _replace_group(wheat, PLAIN_CONSUMPTION)
    expected = [
        _make_problem(
            _get_line(wheat, "  compute_strategy: consumer_sd"),
            "unknown field 'compute_strategy' in group 'consumption'",
        ),
        _make_problem(
            _get_line(wheat, "  parameters:"),
            "unknown field 'parameters' in group 'consumption'",
        ),
        _make_problem(
            _get_line(wheat, "consumption:"), "group 'consumption' is missing 'data_needs'"
        ),
    ]
    assert sorted(_get_problems(inputs_dir)) == sorted(expected)


def test_data_need_written_as_a_group_is_reported(inputs_dir, wheat):
    """`data_needs` under a data need that is not a group is an unknown field."""
    edit(
        wheat,
        "      units: proportion\n",
        "      units: proportion\n"
        "  data_needs:\n"
        "    value:\n"
        "      compute_strategy: identity\n"
        "      parameters:\n"
        "        value: assumed_all\n",
    )
    # The first two `data_needs` are those of the groups `consumption` and `u5_consumption`
    line = _get_line(wheat, "  data_needs:", 3)
    assert _get_problems(inputs_dir) == [
        _make_problem(line, "unknown field 'data_needs' in data need 'fortifiability'")
    ]


def _write_data_needs_that_are_not_a_mapping(path):
    _remove_group_data_needs(path)
    edit(path, "\nu5_consumption:", "  data_needs: share\n\nu5_consumption:")


def _write_empty_data_needs(path):
    _remove_group_data_needs(path)
    edit(path, "\nu5_consumption:", "  data_needs: {}\n\nu5_consumption:")


def _write_group_that_is_not_a_mapping(path):
    _replace_group(path, "consumption: 5\n\n")


@pytest.mark.parametrize(
    "break_group, fragment",
    [
        pytest.param(
            _remove_group_sources,
            "group 'consumption' is missing 'sources'",
            id="without_sources",
        ),
        pytest.param(
            _remove_group_data_needs,
            "group 'consumption' is missing 'data_needs'",
            id="without_data_needs",
        ),
        pytest.param(
            _write_data_needs_that_are_not_a_mapping,
            "'data_needs' of group 'consumption' must be a mapping of data need name to "
            "mapping",
            id="data_needs_not_a_mapping",
        ),
        pytest.param(
            _write_empty_data_needs,
            "'data_needs' of group 'consumption' is empty; give at least one data need",
            id="empty_data_needs",
        ),
        pytest.param(
            _write_group_that_is_not_a_mapping,
            "group 'consumption' must be a mapping of fields",
            id="group_not_a_mapping",
        ),
    ],
)
def test_group_with_a_bad_field_does_not_report_its_data_needs_as_missing(
    inputs_dir, wheat, break_group, fragment
):
    """Each of these problems in a group comes with no `missing data need` problem."""
    break_group(wheat)
    message = load_error(inputs_dir)
    assert fragment in message
    assert "missing data need" not in message


def test_group_with_a_bad_field_reports_only_that_field(inputs_dir, wheat):
    """A group with a problem of its own does not report a required data need that it
    lacks."""
    _remove_group_sources(wheat)
    edit(
        wheat,
        "    mean:\n"
        "      compute_strategy: identity\n"
        "      parameters:\n"
        "        value: nfcms_2021.mean\n",
        "",
    )
    assert _get_problems(inputs_dir) == [
        _make_problem(
            _get_line(wheat, "consumption:"), "group 'consumption' is missing 'sources'"
        )
    ]


def test_group_in_a_file_of_another_scope_is_reported(inputs_dir):
    """A group key in `global.yaml` that belongs in an arm file says where it belongs."""
    path = inputs_dir / "global.yaml"
    _append(
        path,
        "\nconsumption:\n"
        "  sources:\n"
        "    survey:\n"
        "      citation: Example survey, Table 4\n"
        "      value: 30.1\n"
        "      units: g/day\n"
        "  data_needs:\n"
        "    mean:\n"
        "      compute_strategy: identity\n"
        "      parameters:\n"
        "        value: survey\n",
    )
    arm_file = Scope.ARM.describe_file()
    assert arm_file == "<location>/<vehicle>.yaml"
    assert _get_problems(inputs_dir) == [
        _make_problem(
            _get_line(path, "consumption:"),
            f"'consumption' belongs in {arm_file}",
            path="global.yaml",
        )
    ]


# Problems of a data need in a group


def test_data_need_in_a_group_with_sources_is_reported(inputs_dir, wheat):
    """`sources` is an unknown field in a data need of a group."""
    edit(
        wheat,
        "      compute_strategy: consumer_sd\n",
        "      compute_strategy: consumer_sd\n"
        "      sources:\n"
        "        extra_survey:\n"
        "          citation: Example survey, Table 5\n"
        "          value: 12.5\n"
        "          units: g/day\n",
    )
    assert _get_problems(inputs_dir) == [
        _make_problem(
            _get_line(wheat, "      sources:"),
            "unknown field 'sources' in data need 'consumption.sd'",
        )
    ]


def test_data_need_in_a_group_without_compute_strategy_is_reported(inputs_dir, wheat):
    """The problem names the full data need name, at its line."""
    edit(wheat, "      compute_strategy: consumer_share\n", "")
    # The key is written, so the data need is not also reported as missing
    assert _get_problems(inputs_dir) == [
        _make_problem(
            _get_line(wheat, "    share:"),
            "data need 'consumption.share' is missing 'compute_strategy'",
        )
    ]


@pytest.mark.parametrize(
    "field, short_names",
    [
        # `consumption.sd` gives its own reason
        ("reason", ["share", "mean"]),
        ("decider", ["share", "mean", "sd"]),
        ("date_of_decision", ["share", "mean", "sd"]),
    ],
)
def test_decision_field_on_neither_the_data_need_nor_the_group_is_reported(
    inputs_dir, wheat, field, short_names
):
    """The problem names the field, the data need and the group, at the data need's
    line."""
    # The first match is the field of the group, the first key of the file
    edit(wheat, f"  {field}: {GROUP_DECISION[field]}\n", "")
    expected = [
        _make_problem(
            _get_line(wheat, f"    {short_name}:"),
            f"data need 'consumption.{short_name}' is missing '{field}'; give it on the "
            "data need or on the group 'consumption'",
        )
        for short_name in short_names
    ]
    assert sorted(_get_problems(inputs_dir)) == sorted(expected)


def test_unknown_name_under_data_needs_is_reported(inputs_dir, wheat):
    """The problem is `unknown data need` with the full name, at the name's line."""
    edit(
        wheat,
        "  data_needs:\n",
        "  data_needs:\n"
        "    median:\n"
        "      compute_strategy: identity\n"
        "      parameters:\n"
        "        value: nfcms_2021.mean\n",
    )
    assert _get_problems(inputs_dir) == [
        _make_problem(
            _get_line(wheat, "    median:"), "unknown data need 'consumption.median'"
        )
    ]


def test_full_name_as_a_top_level_key_is_reported(inputs_dir, wheat):
    """A top-level key with a dot says where a data need in a group goes."""
    _append(wheat, "\nconsumption.share:\n  reason: misplaced\n")
    assert _get_problems(inputs_dir) == [
        _make_problem(
            _get_line(wheat, "consumption.share:"),
            "'consumption.share' has a dot: a data need in a group goes under 'data_needs' "
            "of its group",
        )
    ]


def test_required_data_need_not_under_data_needs_is_missing(inputs_dir, wheat):
    """A group that lacks one required data need reports it by its full name, at the
    group's line."""
    edit(
        wheat,
        "    mean:\n"
        "      compute_strategy: identity\n"
        "      parameters:\n"
        "        value: nfcms_2021.mean\n",
        "",
    )
    group_line = _get_line(wheat, "consumption:")
    assert group_line == 3
    assert _get_problems(inputs_dir) == [
        _make_problem(
            group_line, "missing data need 'consumption.mean', required for nigeria wheat"
        )
    ]


def test_group_not_written_reports_each_required_data_need(inputs_dir, wheat):
    """A file with no group key reports each required data need of the group, at line
    1."""
    _replace_group(wheat, "")
    expected = [
        _make_problem(1, f"missing data need '{name}', required for nigeria wheat")
        for name in FULL_NAMES
    ]
    assert sorted(_get_problems(inputs_dir)) == sorted(expected)


def test_unknown_compute_strategy_in_a_group_is_reported(inputs_dir, wheat):
    """The problem is at the line of the data need's `compute_strategy`."""
    edit(wheat, "compute_strategy: consumer_sd\n", "compute_strategy: consumer_sdd\n")
    assert _get_problems(inputs_dir) == [
        _make_problem(
            _get_line(wheat, "      compute_strategy: consumer_sdd"),
            "unknown compute strategy 'consumer_sdd'",
        )
    ]


def test_parameter_that_names_no_source_of_the_group_is_reported(inputs_dir, wheat):
    """The problem is at the parameter's line."""
    edit(wheat, "        value: nfcms_2021.mean\n", "        value: nfcms.mean\n")
    assert _get_problems(inputs_dir) == [
        _make_problem(
            _get_line(wheat, "        value: nfcms.mean"),
            "parameter 'value' names source 'nfcms' that does not exist",
        )
    ]


def test_parameter_that_names_no_value_of_a_source_is_reported(inputs_dir, wheat):
    """The problem is at the parameter's line."""
    edit(wheat, SD_REFERENCE, MEDIAN_REFERENCE)
    assert _get_problems(inputs_dir) == [
        _make_problem(
            _get_line(wheat, MEDIAN_REFERENCE.rstrip("\n")),
            "source 'nfcms_2021' has no value 'median'",
        )
    ]


@pytest.mark.parametrize(
    "old, new, occurrence, message",
    [
        pytest.param(
            SD_REFERENCE,
            "",
            3,
            "compute strategy 'consumer_sd' takes parameters ['mean', 'share', "
            "'survey_sd'], got ['mean', 'share']",
            id="strategy_parameters",
        ),
        # identity takes the parameter `value`, not the short name
        pytest.param(
            "        value: nfcms_2021.mean\n",
            "        mean: nfcms_2021.mean\n",
            2,
            "identity takes one parameter, 'value', for 'consumption.mean', got ['mean']",
            id="identity_parameters",
        ),
    ],
)
def test_wrong_parameter_names_in_a_group_are_reported(
    inputs_dir, wheat, old, new, occurrence, message
):
    """A data need whose parameters do not fit its strategy is reported, and the other
    data needs of the group are not."""
    edit(wheat, old, new)
    # The data needs of the group are `share`, `mean` and `sd`, in this order, and
    # `occurrence` picks the `parameters` of the one that the edit broke
    line = _get_line(wheat, "      parameters:", occurrence)
    assert _get_problems(inputs_dir) == [_make_problem(line, message)]


def test_one_bad_data_need_does_not_hide_the_problems_of_another(inputs_dir, wheat):
    """Two data needs of one group with one problem each give two problems."""
    edit(wheat, "compute_strategy: consumer_share\n", "compute_strategy: consumer_sharee\n")
    edit(wheat, SD_REFERENCE, MEDIAN_REFERENCE)
    expected = [
        _make_problem(
            _get_line(wheat, "      compute_strategy: consumer_sharee"),
            "unknown compute strategy 'consumer_sharee'",
        ),
        _make_problem(
            _get_line(wheat, MEDIAN_REFERENCE.rstrip("\n")),
            "source 'nfcms_2021' has no value 'median'",
        ),
    ]
    assert sorted(_get_problems(inputs_dir)) == sorted(expected)


def test_bad_source_of_a_group_is_reported_once(inputs_dir, wheat):
    """A source without `citation` that three data needs use gives one problem."""
    edit(wheat, "      citation: NFCMS 2021, Tables 146 and 147\n", "")
    # The first `nfcms_2021` is the source of the group, the first key of the file
    assert _get_problems(inputs_dir) == [
        _make_problem(
            _get_line(wheat, "    nfcms_2021:"), "source 'nfcms_2021' is missing 'citation'"
        )
    ]


def test_reference_to_a_bad_source_of_a_group_is_not_checked_further(inputs_dir, wheat):
    """A parameter that names a source with a problem adds no problem of its own."""
    edit(wheat, "      citation: NFCMS 2021, Tables 146 and 147\n", "")
    # Without the problem of the source, each of these references has a problem
    edit(wheat, SD_REFERENCE, MEDIAN_REFERENCE)
    edit(wheat, "        value: nfcms_2021.mean\n", "        value: nfcms_2021\n")
    problems = _get_problems(inputs_dir)
    assert problems == [
        _make_problem(
            _get_line(wheat, "    nfcms_2021:"), "source 'nfcms_2021' is missing 'citation'"
        )
    ]
    assert "median" not in "\n".join(problems)


def test_bad_file_that_several_data_needs_use_is_reported_once(inputs_dir, wheat):
    """A CSV with a problem that two data needs reference gives one problem."""
    # `consumption.share` and `consumption.sd` both reference `nfcms_2021.share`
    (inputs_dir / "data" / "nigeria_wheat_share.csv").write_text(
        "wealth_quintile,value\n1,19.1\n2,25.3\n"
    )
    assert _get_problems(inputs_dir) == [
        _make_problem(
            _get_line(wheat, "        share:"),
            "source 'nfcms_2021': file 'nigeria_wheat_share.csv' is missing wealth "
            "quintiles ['3', '4', '5']",
        )
    ]


def test_data_need_in_a_group_that_must_not_vary_by_scenario(inputs_dir, wheat):
    """A file with a `scenario` column is reported for the data need that uses it, and
    not for the other data needs of the group."""
    # Only `consumption.sd` references `nfcms_2021.sd`
    (inputs_dir / "data" / "nigeria_wheat_sd.csv").write_text(
        "scenario,value\nintervention,32.44\n"
    )
    assert _get_problems(inputs_dir) == [
        _make_problem(
            _get_line(wheat, SD_REFERENCE.rstrip("\n")),
            "'consumption.sd' does not vary by scenario",
        )
    ]


# The problem collector


def test_collector_raises_each_distinct_problem_once_in_order():
    """Adding one problem twice and another once raises two problems, in the order first
    added."""
    with pytest.raises(InputError) as error:
        with ProblemCollector() as problems:
            problems.add("nigeria/wheat.yaml", 7, "first")
            problems.add("global.yaml", 3, "second")
            problems.add("nigeria/wheat.yaml", 7, "first")
    assert [str(problem) for problem in error.value.problems] == [
        "nigeria/wheat.yaml:7: first",
        "global.yaml:3: second",
    ]
    assert str(error.value) == "nigeria/wheat.yaml:7: first\nglobal.yaml:3: second"


@pytest.mark.parametrize(
    "other",
    [
        pytest.param(("global.yaml", 7, "first"), id="another_path"),
        pytest.param(("nigeria/wheat.yaml", 8, "first"), id="another_line"),
        pytest.param(("nigeria/wheat.yaml", 7, "second"), id="another_message"),
    ],
)
def test_collector_keeps_problems_that_differ_in_one_part(other):
    """Two problems are the same only if their path, line and message are all equal."""
    with pytest.raises(InputError) as error:
        with ProblemCollector() as problems:
            problems.add("nigeria/wheat.yaml", 7, "first")
            problems.add(*other)
    assert len(error.value.problems) == 2


def test_collector_count_includes_repeated_problems():
    """The count after adding one problem twice is two."""
    with pytest.raises(InputError) as error:
        with ProblemCollector() as problems:
            assert problems.count == 0
            problems.add("nigeria/wheat.yaml", 7, "first")
            assert problems.count == 1
            problems.add("nigeria/wheat.yaml", 7, "first")
            assert problems.count == 2
    # The error still holds the problem once
    assert len(error.value.problems) == 1
