"""Tests of the JSON Schemas for the YAML inputs files.

The schemas under test come from `schema.build_schemas` with the test kinds, the Nigeria
wheat arm and the sample strategies, unless a test says that it uses the real ones.
"""

import datetime
import functools
import json
import pathlib

import pytest
import yaml
from jsonschema import Draft7Validator
from loguru import logger

from lsff_utils import config_utils
from lsff_utils.data_prep.arms import Arm
from lsff_utils.data_prep.compute import strategies
from lsff_utils.data_prep.compute.strategies import StrategyRegistry
from lsff_utils.data_prep.inputs import fields, schema, validation
from lsff_utils.data_prep.inputs.errors import ProblemCollector
from lsff_utils.data_prep.layout import Scope
from tests.conftest import (
    INDIA_RICE,
    NIGERIA_WHEAT,
    SAMPLE_INPUTS,
    TEST_KINDS,
    use_sample_strategies,
)

with use_sample_strategies():
    SAMPLE_STRATEGY_NAMES = StrategyRegistry().get_strategy_names()

DRAFT_07 = "http://json-schema.org/draft-07/schema#"
NIGERIA_RICE = Arm("nigeria", "rice", ("iron",), ("intervention",))
NEED_FIELDS = (
    "reason",
    "decider",
    "date_of_decision",
    "compute_strategy",
    "parameters",
    "sources",
)
NON_SOURCE_KINDS = ("gates_foundation", "lit", "hces", "dhs")
SCHEMA_FILES = {
    Scope.ARM: "arm.schema.json",
    Scope.LOCATION: "location.schema.json",
    Scope.GLOBAL: "global.schema.json",
}
WRITE_COMMAND = "make schemas"

# The committed files come from the location of this file. `paths.REPO_ROOT` and
# `config_utils.CONFIG_DIR` come from the location of the installed package, which is
# outside the repository when the package is not installed in editable mode, as in CI.
REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
REAL_CONFIG_DIR = REPO_ROOT / "0050_config"
COMMITTED_SCHEMA_DIR = REPO_ROOT / "0100_data_prep" / "schema"
COMMITTED_INPUTS_DIR = REPO_ROOT / "0100_data_prep" / "inputs"


@pytest.fixture
def real_config(monkeypatch):
    """Point the arm list at the config directory of this checkout, so `write_schemas`
    reads the real arms when the package is not installed in editable mode."""
    monkeypatch.setattr(config_utils, "CONFIG_DIR", REAL_CONFIG_DIR)


@functools.cache
def _build_test_schemas():
    """The schemas for the test kinds, the Nigeria wheat arm and the sample strategies."""
    return schema.build_schemas(TEST_KINDS, [NIGERIA_WHEAT], SAMPLE_STRATEGY_NAMES)


def _convert_dates(value):
    """The value with each date replaced by its ISO string, as an editor reads it."""
    if isinstance(value, dict):
        return {key: _convert_dates(entry) for key, entry in value.items()}
    if isinstance(value, list):
        return [_convert_dates(entry) for entry in value]
    if isinstance(value, datetime.date):
        return value.isoformat()
    return value


def _read_yaml(path):
    """The content of a YAML file with dates as strings. An empty file is a mapping."""
    content = yaml.safe_load(path.read_text())
    return _convert_dates({} if content is None else content)


def _get_errors(json_schema, instance):
    """Each problem that the schema finds in the instance, as its location and message."""
    errors = Draft7Validator(json_schema).iter_errors(instance)
    return [
        f"{'/'.join(str(part) for part in error.absolute_path)}: {error.message}"
        for error in errors
    ]


def _make_value_source(**fields):
    """A valid source that gives one number, with the given fields added or replaced."""
    source = {"citation": "Research team assumption", "value": 1.0, "units": "proportion"}
    return {**source, **fields}


def _make_file_source(**fields):
    """A valid source that gives a file, with the given fields added or replaced."""
    source = {"citation": "NFCMS 2021, Table 150", "file": "u5_mean.csv", "units": "g/day"}
    return {**source, **fields}


def _make_values_source(**named_values):
    """A valid source with named values, with the given named values added or replaced."""
    values = {
        "share": {"value": 40, "units": "%"},
        "mean": {"file": "nigeria_wheat_mean.csv", "units": "g/day"},
    }
    return {
        "citation": "NFCMS 2021, Tables 146 and 147",
        "values": {**values, **named_values},
    }


def _make_need(**fields):
    """A valid data need, with the given fields added or replaced."""
    need = {
        "reason": "All wheat flour in Nigeria is industrially milled",
        "decider": "research team",
        "date_of_decision": "2026-10-01",
        "compute_strategy": "identity",
        "parameters": {"value": "survey"},
        "sources": {"survey": _make_value_source()},
    }
    return {**need, **fields}


def _get_need_errors(need):
    """The problems of an arm file that holds this data need as `fortifiability`."""
    return _get_errors(_build_test_schemas()[Scope.ARM], {"fortifiability": need})


def _get_source_errors(source):
    """The problems of an arm file whose one data need has this one source."""
    return _get_need_errors(_make_need(sources={"survey": source}))


# The schemas as a whole


def test_every_scope_has_a_schema():
    """build_schemas returns a schema for the arm, location and global scopes."""
    schemas = _build_test_schemas()
    assert set(schemas) == {Scope.ARM, Scope.LOCATION, Scope.GLOBAL}
    for scope, json_schema in schemas.items():
        assert isinstance(json_schema, dict), scope


@pytest.mark.parametrize("scope", list(Scope))
def test_each_schema_is_a_valid_draft_07_schema(scope):
    """Each schema names draft-07 and passes the draft-07 check of a JSON Schema."""
    json_schema = _build_test_schemas()[scope]
    assert json_schema["$schema"] == DRAFT_07
    Draft7Validator.check_schema(json_schema)


def test_schemas_do_not_depend_on_argument_order():
    """Arms and strategy names in another order give equal schemas."""
    arms = [NIGERIA_WHEAT, NIGERIA_RICE]
    names = list(SAMPLE_STRATEGY_NAMES)
    # The other order must differ, or the test compares a call with itself
    assert len(names) > 1
    schemas = schema.build_schemas(TEST_KINDS, arms, names)
    reordered = schema.build_schemas(TEST_KINDS, arms[::-1], names[::-1])
    assert schemas == reordered


# Sample files: what a valid file looks like


def test_fixture_arm_file_is_valid():
    """The fixture nigeria/wheat.yaml is valid against the arm schema."""
    content = _read_yaml(SAMPLE_INPUTS / "nigeria" / "wheat.yaml")
    assert content
    assert _get_errors(_build_test_schemas()[Scope.ARM], content) == []


def test_fixture_global_file_is_valid():
    """The fixture global.yaml is valid against the global schema."""
    content = _read_yaml(SAMPLE_INPUTS / "global.yaml")
    assert content
    assert _get_errors(_build_test_schemas()[Scope.GLOBAL], content) == []


@pytest.mark.parametrize("location", ["nigeria", "india"])
def test_fixture_location_file_is_valid(location):
    """The fixture location files are valid against the location schema: Nigeria's,
    which has the DHS data needs, and India's, which has none."""
    content = _read_yaml(SAMPLE_INPUTS / location / "location.yaml")
    assert _get_errors(_build_test_schemas()[Scope.LOCATION], content) == []


def test_fixture_india_rice_file_is_valid():
    """The fixture india/rice.yaml, which uses hces lookups, is valid against the arm
    schema of the India rice arm."""
    schemas = schema.build_schemas(TEST_KINDS, [INDIA_RICE], SAMPLE_STRATEGY_NAMES)
    content = _read_yaml(SAMPLE_INPUTS / "india" / "rice.yaml")
    assert _get_errors(schemas[Scope.ARM], content) == []


# Data need names


def test_arm_schema_allows_a_name_for_each_fortificant():
    """The arm schema allows iron_baseline_concentration and folate_baseline_concentration
    for an arm with iron and folate."""
    assert set(NIGERIA_WHEAT.fortificants) == {"iron", "folate"}
    content = {
        "iron_baseline_concentration": _make_need(),
        "folate_baseline_concentration": _make_need(),
    }
    assert _get_errors(_build_test_schemas()[Scope.ARM], content) == []


def test_global_schema_allows_a_name_for_each_vehicle():
    """With a wheat arm and a rice arm, the global schema allows wheat_hb_effect and
    rice_hb_effect."""
    content = {"wheat_hb_effect": _make_need(), "rice_hb_effect": _make_need()}
    schemas = schema.build_schemas(
        TEST_KINDS, [NIGERIA_WHEAT, NIGERIA_RICE], SAMPLE_STRATEGY_NAMES
    )
    assert _get_errors(schemas[Scope.GLOBAL], content) == []
    # The rice name comes from the rice arm: with the wheat arm alone it is not allowed
    assert _get_errors(_build_test_schemas()[Scope.GLOBAL], content)


@pytest.mark.parametrize(
    "name",
    ["fortifyability", "zinc_baseline_concentration", "{fortificant}_baseline_concentration"],
)
def test_unknown_data_need_name_is_invalid(name):
    """A data need whose name no kind gives is invalid."""
    arm_schema = _build_test_schemas()[Scope.ARM]
    assert _get_errors(arm_schema, {"fortifiability": _make_need()}) == []
    assert _get_errors(arm_schema, {name: _make_need()})


def test_data_need_of_another_scope_is_invalid():
    """An arm-level data need in global.yaml is invalid, and a global one in an arm file
    is invalid."""
    schemas = _build_test_schemas()
    arm_content = {"fortifiability": _make_need()}
    global_content = {"wheat_hb_effect": _make_need()}
    assert _get_errors(schemas[Scope.ARM], arm_content) == []
    assert _get_errors(schemas[Scope.GLOBAL], global_content) == []
    assert _get_errors(schemas[Scope.GLOBAL], arm_content)
    assert _get_errors(schemas[Scope.ARM], global_content)


def test_lookup_source_in_global_file_is_invalid():
    """A gates_foundation source is valid in an arm file and invalid in global.yaml."""
    schemas = _build_test_schemas()
    need = _make_need(
        parameters={"value": "gates_foundation.share"},
        sources={"gates_foundation": _make_lookup_source()},
    )
    assert _get_errors(schemas[Scope.ARM], {"fortifiability": need}) == []
    assert _get_errors(schemas[Scope.GLOBAL], {"wheat_hb_effect": need})


@pytest.mark.parametrize("scope", list(Scope))
def test_no_data_need_is_required(scope):
    """An empty mapping is valid against the schema of each scope."""
    assert _get_errors(_build_test_schemas()[scope], {}) == []


@pytest.mark.parametrize("name", ["fortifiability", "wheat_hb_effect", "dhs_wealth"])
def test_location_schema_allows_no_data_needs(name):
    """With no location-level kind, any data need in a location file is invalid."""
    kinds = [kind for kind in TEST_KINDS if kind.scope != Scope.LOCATION]
    schemas = schema.build_schemas(kinds, [NIGERIA_WHEAT], SAMPLE_STRATEGY_NAMES)
    # The body is valid, so only the name can make the file invalid
    assert _get_need_errors(_make_need()) == []
    assert _get_errors(schemas[Scope.LOCATION], {name: _make_need()})


# The fields of a data need


@pytest.mark.parametrize("field", NEED_FIELDS)
def test_data_need_missing_a_field_is_invalid(field):
    """A data need that lacks any one of its six fields is invalid."""
    need = _make_need()
    assert set(need) == set(NEED_FIELDS)
    assert _get_need_errors(need) == []
    del need[field]
    assert _get_need_errors(need)


def test_data_need_with_an_unknown_field_is_invalid():
    """A data need with a field that is not one of the six is invalid."""
    assert _get_need_errors(_make_need()) == []
    assert _get_need_errors(_make_need(notes="Checked against the survey report"))


def test_unknown_compute_strategy_is_invalid():
    """A compute_strategy that the strategy names do not hold is invalid."""
    for name in SAMPLE_STRATEGY_NAMES:
        assert _get_need_errors(_make_need(compute_strategy=name)) == [], name
    assert "consumer_cvv" not in SAMPLE_STRATEGY_NAMES
    assert _get_need_errors(_make_need(compute_strategy="consumer_cvv"))


def test_parameter_that_is_not_a_string_is_invalid():
    """A parameter whose value is a mapping is invalid."""
    assert _get_need_errors(_make_need(parameters={"value": "survey"})) == []
    # A mapping with `source` is the form planned for sources from extracts. The loader
    # does not accept it yet, so the schema must not accept it either.
    assert _get_need_errors(_make_need(parameters={"value": {"source": "survey"}}))


@pytest.mark.parametrize(
    "get_errors, valid, field, value",
    [
        pytest.param(_get_need_errors, _make_need(), "reason", 5, id="need_reason"),
        pytest.param(_get_need_errors, _make_need(), "decider", 5, id="need_decider"),
        pytest.param(
            _get_need_errors, _make_need(), "date_of_decision", 5, id="need_date_of_decision"
        ),
        pytest.param(
            _get_need_errors, _make_need(), "compute_strategy", 5, id="need_compute_strategy"
        ),
        pytest.param(
            _get_need_errors, _make_need(), "parameters", "survey", id="need_parameters"
        ),
        pytest.param(
            _get_need_errors,
            _make_need(),
            "parameters",
            {"value": 5},
            id="need_parameters_entry",
        ),
        pytest.param(_get_need_errors, _make_need(), "sources", "survey", id="need_sources"),
        pytest.param(
            _get_need_errors,
            _make_need(),
            "sources",
            {"survey": "Research team assumption"},
            id="need_sources_entry",
        ),
        pytest.param(
            _get_source_errors, _make_value_source(), "citation", 5, id="source_citation"
        ),
        pytest.param(
            _get_source_errors,
            _make_value_source(year=2021),
            "year",
            [2019, 2021],
            id="source_year_list",
        ),
        pytest.param(
            _get_source_errors,
            _make_value_source(year=2021),
            "year",
            True,
            id="source_year_boolean",
        ),
        pytest.param(_get_source_errors, _make_file_source(), "file", 5, id="source_file"),
        pytest.param(_get_source_errors, _make_value_source(), "units", 5, id="source_units"),
        pytest.param(
            _get_source_errors, _make_values_source(), "values", "share", id="source_values"
        ),
    ],
)
def test_field_of_the_wrong_type_is_invalid(get_errors, valid, field, value):
    """A field of a data need or of a source whose value has the wrong type is invalid."""
    # The control has the field, so the test replaces a valid value and adds no field
    assert field in valid
    assert get_errors(valid) == []
    assert get_errors({**valid, field: value})


# Sources


def test_source_without_citation_is_invalid():
    """A source that lacks citation is invalid."""
    source = _make_value_source()
    assert _get_source_errors(source) == []
    del source["citation"]
    assert _get_source_errors(source)


def test_source_with_an_unknown_field_is_invalid():
    """A source with a field that no source has is invalid."""
    assert _get_source_errors(_make_value_source()) == []
    assert _get_source_errors(_make_value_source(cite="Research team assumption"))


@pytest.mark.parametrize("year", [2021, "2019-2021"])
def test_source_with_year_is_valid(year):
    """A source with a year that is a number, or a string, is valid."""
    assert _get_source_errors(_make_value_source(year=year)) == []


def test_source_with_no_value_kind_is_invalid():
    """A source with none of value, values and file is invalid."""
    source = _make_value_source()
    assert _get_source_errors(source) == []
    del source["value"]
    assert _get_source_errors(source)
    # Without units too, so the units of the source are not what makes it invalid
    del source["units"]
    assert _get_source_errors(source)


def test_source_with_two_value_kinds_is_invalid():
    """A source with both value and file is invalid."""
    assert _get_source_errors(_make_value_source()) == []
    assert _get_source_errors(_make_file_source()) == []
    assert _get_source_errors(_make_value_source(file="nigeria_u5_mean.csv"))


@pytest.mark.parametrize("kind", NON_SOURCE_KINDS)
def test_source_of_an_unknown_kind_is_invalid(kind):
    """A source that gives gates_foundation, lit, hces or dhs as a field is invalid. A
    lookup is a source with one of these names, not a field of a source."""
    lookup = {"data_source": "NFCMS, Table 12"}
    assert _get_source_errors(_make_value_source()) == []
    # In place of the value
    assert _get_source_errors({"citation": "NFCMS 2021", kind: lookup})
    # Next to the value
    assert _get_source_errors(_make_value_source(**{kind: lookup}))


@pytest.mark.parametrize("make_source", [_make_value_source, _make_file_source])
def test_value_or_file_source_without_units_is_invalid(make_source):
    """A source with value, or with file, that lacks units is invalid."""
    source = make_source()
    assert _get_source_errors(source) == []
    del source["units"]
    assert _get_source_errors(source)


@pytest.mark.parametrize("make_source", [_make_value_source, _make_file_source])
def test_unknown_unit_is_invalid(make_source):
    """A source whose units is not a known unit is invalid."""
    assert "furlongs" not in strategies.KNOWN_UNITS
    assert _get_source_errors(make_source()) == []
    assert _get_source_errors(make_source(units="furlongs"))


@pytest.mark.parametrize("unit", sorted(strategies.KNOWN_UNITS))
def test_every_known_unit_is_valid(unit):
    """A source is valid with each unit of strategies.KNOWN_UNITS."""
    assert _get_source_errors(_make_value_source(units=unit)) == []


@pytest.mark.parametrize("value", ["high", {"intervention": 40}])
def test_source_value_that_is_not_a_number_is_invalid(value):
    """A source whose value is a string, or a mapping, is invalid."""
    assert _get_source_errors(_make_value_source(value=40)) == []
    assert _get_source_errors(_make_value_source(value=value))


# Named values


def test_values_source_with_units_on_the_source_is_invalid():
    """A source with values that also has units of its own is invalid."""
    source = _make_values_source()
    assert _get_source_errors(source) == []
    source["units"] = "g/day"
    assert _get_source_errors(source)


def test_empty_values_is_invalid():
    """A source whose values is an empty mapping is invalid."""
    source = _make_values_source()
    assert _get_source_errors(source) == []
    source["values"] = {}
    assert _get_source_errors(source)


def test_named_value_without_units_is_invalid():
    """A named value that lacks units is invalid."""
    assert _get_source_errors(_make_values_source(share={"value": 40, "units": "%"})) == []
    assert _get_source_errors(_make_values_source(share={"value": 40}))


def test_named_value_with_value_and_file_is_invalid():
    """A named value with both value and file is invalid, and so is one with neither."""
    with_value = {"value": 40, "units": "%"}
    with_file = {"file": "nigeria_wheat_share.csv", "units": "%"}
    assert _get_source_errors(_make_values_source(share=with_value)) == []
    assert _get_source_errors(_make_values_source(share=with_file)) == []
    assert _get_source_errors(_make_values_source(share={**with_value, **with_file}))
    assert _get_source_errors(_make_values_source(share={"units": "%"}))


def test_named_value_with_an_unknown_field_is_invalid():
    """A named value with a field such as citation is invalid."""
    share = {"value": 40, "units": "%"}
    assert _get_source_errors(_make_values_source(share=share)) == []
    assert _get_source_errors(_make_values_source(share={**share, "citation": "Table 146"}))


def test_named_value_with_an_unknown_unit_is_invalid():
    """A named value whose units is not a known unit is invalid."""
    assert "furlongs" not in strategies.KNOWN_UNITS
    with_value = {"value": 40, "units": "%"}
    with_file = {"file": "nigeria_wheat_share.csv", "units": "%"}
    assert _get_source_errors(_make_values_source(share=with_value)) == []
    assert _get_source_errors(_make_values_source(share=with_file)) == []
    assert _get_source_errors(_make_values_source(share={**with_value, "units": "furlongs"}))
    assert _get_source_errors(_make_values_source(share={**with_file, "units": "furlongs"}))


def test_named_value_of_the_wrong_type_is_invalid():
    """A named value whose value is not a number, or whose file is not a string, is
    invalid."""
    with_value = {"value": 40, "units": "%"}
    with_file = {"file": "nigeria_wheat_share.csv", "units": "%"}
    assert _get_source_errors(_make_values_source(share=with_value)) == []
    assert _get_source_errors(_make_values_source(share=with_file)) == []
    assert _get_source_errors(_make_values_source(share={**with_value, "value": "high"}))
    assert _get_source_errors(_make_values_source(share={**with_file, "file": 5}))


# The schema and the loader

LOOKUP = {"data_source": "NFCMS, Table 12"}
NAMED_VALUE = {"value": 40, "units": "%"}
NAMED_FILE = {"file": "nigeria_wheat_share.csv", "units": "%"}
SOURCE_BODIES = [
    # Valid sources
    pytest.param(_make_value_source(), id="value_source"),
    pytest.param(_make_file_source(), id="file_source"),
    pytest.param(_make_values_source(), id="values_source"),
    pytest.param(_make_value_source(year=2021), id="year_number"),
    pytest.param(_make_value_source(year="2019-2021"), id="year_string"),
    pytest.param(_make_values_source(share=NAMED_FILE), id="named_value_with_file"),
    # The fields of a source
    pytest.param({"value": 1.0, "units": "proportion"}, id="missing_citation"),
    pytest.param(_make_value_source(cite="Research team assumption"), id="unknown_field"),
    # The value kinds
    pytest.param({"citation": "NFCMS 2021"}, id="no_value_kind"),
    pytest.param({"citation": "NFCMS 2021", "units": "g/day"}, id="no_value_kind_with_units"),
    pytest.param(_make_value_source(file="nigeria_u5_mean.csv"), id="value_and_file"),
    pytest.param(_make_value_source(values={"share": NAMED_VALUE}), id="value_and_values"),
    pytest.param(_make_file_source(values={"share": NAMED_VALUE}), id="file_and_values"),
    pytest.param(
        {**_make_values_source(), "value": 1.0, "file": "nigeria_u5_mean.csv"},
        id="value_file_and_values",
    ),
    pytest.param(
        _make_value_source(file="nigeria_u5_mean.csv", values={"share": NAMED_VALUE}),
        id="value_file_and_values_with_units",
    ),
    *[
        pytest.param({"citation": "NFCMS 2021", kind: LOOKUP}, id=f"{kind}_alone")
        for kind in NON_SOURCE_KINDS
    ],
    # The units of a source
    pytest.param({"citation": "NFCMS 2021", "value": 1.0}, id="value_without_units"),
    pytest.param({"citation": "NFCMS 2021", "file": "u5_mean.csv"}, id="file_without_units"),
    pytest.param(_make_value_source(units="furlongs"), id="value_with_unknown_unit"),
    pytest.param(_make_file_source(units="furlongs"), id="file_with_unknown_unit"),
    pytest.param(_make_value_source(units=5), id="units_not_a_string"),
    # The types of a source
    pytest.param(_make_value_source(value="high"), id="value_a_string"),
    pytest.param(_make_file_source(file=5), id="file_a_number"),
    pytest.param(_make_value_source(year=[2019, 2021]), id="year_a_list"),
    # Named values
    pytest.param({**_make_values_source(), "units": "g/day"}, id="values_with_source_units"),
    pytest.param({"citation": "NFCMS 2021", "values": {}}, id="empty_values"),
    pytest.param({"citation": "NFCMS 2021", "values": "share"}, id="values_not_a_mapping"),
    pytest.param(_make_values_source(share={"value": 40}), id="named_value_without_units"),
    pytest.param(
        _make_values_source(share={**NAMED_VALUE, **NAMED_FILE}),
        id="named_value_with_value_and_file",
    ),
    pytest.param(_make_values_source(share={"units": "%"}), id="named_value_with_neither"),
    pytest.param(
        _make_values_source(share={**NAMED_VALUE, "citation": "Table 146"}),
        id="named_value_with_unknown_field",
    ),
    pytest.param(
        _make_values_source(share={"value": 40, "units": "furlongs"}),
        id="named_value_with_unknown_unit",
    ),
    pytest.param(
        _make_values_source(share={"value": "high", "units": "%"}),
        id="named_value_not_a_number",
    ),
    pytest.param(_make_values_source(share=40), id="values_entry_not_a_mapping"),
]
"""Source bodies, valid and invalid, that the schema and the loader must judge alike.
A non-finite number and a date are left out: there the two differ by design."""


@pytest.mark.parametrize("body", SOURCE_BODIES)
def test_schema_and_loader_agree_on_a_source(body):
    """The schema accepts a source exactly when the loader's check of the source accepts
    it."""
    # The collector is not used as a context manager, so it raises no InputError
    problems = ProblemCollector()
    loader_accepts = validation.check_source(
        name="survey",
        body=body,
        line=1,
        display_path="nigeria/wheat.yaml",
        problems=problems,
    )
    schema_errors = _get_source_errors(body)
    schema_accepts = schema_errors == []
    loader_problems = [str(problem) for problem in problems.problems]
    assert schema_accepts == loader_accepts, (
        f"the schema accepts: {schema_accepts}, with errors {schema_errors}. "
        f"The loader accepts: {loader_accepts}, with problems {loader_problems}"
    )


def _make_lookup_source(**lookup_values):
    """A valid lookup source, with the given values added or replaced."""
    values = {"share": {"metric": "coverage", "units": "proportion"}}
    return {"values": {**values, **lookup_values}}


GATES_FOUNDATION_BODIES = [
    # Valid lookups
    pytest.param(_make_lookup_source(), id="lookup"),
    pytest.param({**_make_lookup_source(), "citation": "GF workbook"}, id="with_citation"),
    pytest.param(
        _make_lookup_source(
            share={
                "metric": "coverage",
                "year": 2035,
                "wealth_quintile": "total",
                "units": "%",
            }
        ),
        id="with_filters",
    ),
    pytest.param(
        _make_lookup_source(
            share={"metric": "coverage", "source_sheet": "Coverage Over Time", "units": "%"}
        ),
        id="with_source_sheet",
    ),
    # The fields of a lookup source
    pytest.param({"citation": "GF workbook"}, id="missing_values"),
    pytest.param({"values": {}}, id="empty_values"),
    pytest.param({"values": "share"}, id="values_not_a_mapping"),
    pytest.param({**_make_lookup_source(), "units": "%"}, id="units_on_source"),
    pytest.param({**_make_lookup_source(), "value": 1.0}, id="value_on_source"),
    pytest.param({**_make_lookup_source(), "year": 2035}, id="year_on_source"),
    # The fields of a lookup value
    pytest.param(_make_lookup_source(share={"units": "%"}), id="missing_metric"),
    pytest.param(_make_lookup_source(share={"metric": "coverage"}), id="missing_units"),
    pytest.param(
        _make_lookup_source(share={"metric": "coverage", "units": "furlongs"}),
        id="unknown_unit",
    ),
    pytest.param(
        _make_lookup_source(
            share={"metric": "coverage", "stratum_type": "national", "units": "%"}
        ),
        id="unknown_filter",
    ),
    pytest.param(
        _make_lookup_source(share={"metric": "coverage", "value": 1.0, "units": "%"}),
        id="value_in_lookup_value",
    ),
    pytest.param(
        _make_lookup_source(share={"metric": ["coverage"], "units": "%"}),
        id="filter_a_list",
    ),
    pytest.param(
        _make_lookup_source(share={"metric": "coverage", "source_sheet": 3, "units": "%"}),
        id="source_sheet_a_number",
    ),
    pytest.param(
        _make_lookup_source(share={"metric": "coverage", "sex": "female", "units": "%"}),
        id="microdata_filter",
    ),
]
"""gates_foundation source bodies, valid and invalid, that the schema and the loader must
judge alike."""

MICRODATA_BODIES = [
    pytest.param(_make_lookup_source(), id="lookup"),
    pytest.param(
        _make_lookup_source(
            share={
                "metric": "hemoglobin_mean_disparities",
                "sex": "female",
                "age_start": 15,
                "age_end": 125,
                "pregnant": "pregnant",
                "wealth_quintile": 3,
                "units": "g/L",
            }
        ),
        id="with_filters",
    ),
    pytest.param(
        _make_lookup_source(share={"metric": "coverage", "year": 2035, "units": "%"}),
        id="gates_foundation_filter",
    ),
    pytest.param(
        _make_lookup_source(share={"metric": "coverage", "location": "india", "units": "%"}),
        id="extract_column_that_is_not_a_filter",
    ),
    pytest.param(
        _make_lookup_source(share={"metric": "coverage", "age_start": "15", "units": "%"}),
        id="age_start_a_string",
    ),
    pytest.param(
        _make_lookup_source(share={"metric": "coverage", "sex": 1, "units": "%"}),
        id="sex_a_number",
    ),
    pytest.param(_make_lookup_source(share={"units": "%"}), id="missing_metric"),
]
"""dhs and hces source bodies, valid and invalid, that the schema and the loader must
judge alike."""

LOOKUP_CASES = [
    *[
        pytest.param("gates_foundation", *case.values, id=case.id)
        for case in GATES_FOUNDATION_BODIES
    ],
    *[
        pytest.param(name, *case.values, id=f"{name}-{case.id}")
        for name in ("dhs", "hces")
        for case in MICRODATA_BODIES
    ],
]


@pytest.mark.parametrize("name, body", LOOKUP_CASES)
def test_schema_and_loader_agree_on_a_lookup_source(name, body):
    """The schema accepts a lookup source exactly when the loader's check of the source
    accepts it."""
    problems = ProblemCollector()
    loader_accepts = validation.check_source(
        name=name,
        body=body,
        line=1,
        display_path="nigeria/wheat.yaml",
        problems=problems,
    )
    need = _make_need(
        parameters={"value": f"{name}.share"},
        sources={name: body},
    )
    schema_errors = _get_need_errors(need)
    schema_accepts = schema_errors == []
    loader_problems = [str(problem) for problem in problems.problems]
    assert schema_accepts == loader_accepts, (
        f"the schema accepts: {schema_accepts}, with errors {schema_errors}. "
        f"The loader accepts: {loader_accepts}, with problems {loader_problems}"
    )


# The schema line


@pytest.mark.parametrize(
    "scope, line",
    [
        (Scope.ARM, "# yaml-language-server: $schema=../../schema/arm.schema.json"),
        (Scope.LOCATION, "# yaml-language-server: $schema=../../schema/location.schema.json"),
        (Scope.GLOBAL, "# yaml-language-server: $schema=../schema/global.schema.json"),
    ],
)
def test_schema_line_names_the_schema_of_each_scope(scope, line):
    """get_schema_line gives the yaml-language-server comment with the relative path of
    the scope's schema file: two directories up for arm and location, one for global."""
    assert schema.get_schema_line(scope) == line


@pytest.mark.parametrize("scope", list(Scope))
def test_schema_file_name_of_each_scope(scope):
    """get_schema_file gives arm.schema.json, location.schema.json and global.schema.json."""
    assert schema.get_schema_file(scope) == SCHEMA_FILES[scope]


# The committed schemas and inputs files


def test_write_schemas_writes_one_file_for_each_scope(tmp_path, real_config):
    """write_schemas creates the directory, writes the three files and returns their
    paths. Each file is JSON that ends with a newline."""
    schema_dir = tmp_path / "schema"
    assert not schema_dir.exists()

    written = schema.write_schemas(schema_dir)

    expected = [schema_dir / SCHEMA_FILES[scope] for scope in Scope]
    assert list(written) == expected
    assert sorted(schema_dir.iterdir()) == sorted(expected)
    for path in expected:
        text = path.read_text()
        assert text.endswith("\n"), path.name
        assert isinstance(json.loads(text), dict), path.name


def test_write_schemas_gives_the_same_text_each_time(tmp_path, real_config):
    """Writing the schemas to two directories gives files with identical text."""
    first = schema.write_schemas(tmp_path / "first")
    second = schema.write_schemas(tmp_path / "second")
    assert [path.name for path in first] == [path.name for path in second]
    assert len(first) == len(Scope)
    for first_path, second_path in zip(first, second):
        assert first_path.read_text() == second_path.read_text(), first_path.name


def test_written_schemas_use_the_real_kinds_arms_and_strategies(tmp_path, real_config):
    """The written arm schema allows a data need of the real kinds for a real fortificant,
    and its compute strategies are the names of the real registry."""
    schema.write_schemas(tmp_path)
    arm_schema = json.loads((tmp_path / SCHEMA_FILES[Scope.ARM]).read_text())

    # `{fortificant}_baseline_any_coverage` is a real kind that the test kinds do not have
    content = {
        "fortifiability": _make_need(),
        "iron_baseline_any_coverage": _make_need(),
        "folate_baseline_any_coverage": _make_need(),
    }
    assert _get_errors(arm_schema, content) == []
    assert _get_errors(arm_schema, {"zinc_baseline_any_coverage": _make_need()})

    real_names = StrategyRegistry().get_strategy_names()
    assert "identity" in real_names
    for name in real_names:
        need = _make_need(compute_strategy=name)
        assert _get_errors(arm_schema, {"fortifiability": need}) == [], name
    assert "no_such_strategy" not in real_names
    need = _make_need(compute_strategy="no_such_strategy")
    assert _get_errors(arm_schema, {"fortifiability": need})


def test_committed_schemas_are_current(tmp_path, real_config):
    """The text of each committed schema equals what write_schemas writes.
    The failure message gives the command that writes the schemas again."""
    written = schema.write_schemas(tmp_path)
    assert len(written) == len(Scope)
    for path in written:
        committed = COMMITTED_SCHEMA_DIR / path.name
        assert (
            committed.is_file()
        ), f"{committed} does not exist. Write the schemas with: {WRITE_COMMAND}"
        assert (
            committed.read_text() == path.read_text()
        ), f"{committed} is out of date. Write the schemas again with: {WRITE_COMMAND}"


def test_committed_inputs_files_name_and_pass_their_schema():
    """Each YAML file under 0100_data_prep/inputs/ starts with the schema line of its
    scope, and is valid against the committed schema of that scope."""
    files = sorted(COMMITTED_INPUTS_DIR.rglob("*.yaml"))
    assert files, f"no YAML files under {COMMITTED_INPUTS_DIR}"
    for path in files:
        display_path = path.relative_to(COMMITTED_INPUTS_DIR).as_posix()
        scope = Scope.from_path(display_path)
        first_lines = path.read_text().splitlines()[:1]
        assert first_lines == [schema.get_schema_line(scope)], display_path
        schema_file = COMMITTED_SCHEMA_DIR / schema.get_schema_file(scope)
        json_schema = json.loads(schema_file.read_text())
        assert _get_errors(json_schema, _read_yaml(path)) == [], display_path


def test_main_writes_to_schema_dir(tmp_path, monkeypatch, real_config):
    """main writes the three files to SCHEMA_DIR, here set to a temporary directory, and
    logs the path of each."""
    schema_dir = tmp_path / "schema"
    monkeypatch.setattr(schema, "SCHEMA_DIR", schema_dir)
    messages = []
    sink = logger.add(messages.append, format="{message}", level="INFO")

    try:
        schema.main()
    finally:
        logger.remove(sink)

    expected = [schema_dir / SCHEMA_FILES[scope] for scope in Scope]
    assert [message.strip() for message in messages] == [f"Wrote {path}" for path in expected]
    assert sorted(schema_dir.iterdir()) == sorted(expected)
    for path in expected:
        assert isinstance(json.loads(path.read_text()), dict), path.name


# Groups

DECISION_FIELDS = ("reason", "decider", "date_of_decision")
SHORT_NAMES = ("share", "mean", "sd")


def _make_group_need(**fields):
    """A valid data need in a group, with the given fields added or replaced.

    It has no decision fields: it takes them from the group.
    """
    need = {"compute_strategy": "identity", "parameters": {"value": "survey"}}
    return {**need, **fields}


def _make_decision():
    """Valid decision fields, for a group or for a data need in a group."""
    return {
        "reason": "NFCMS share and mean",
        "decider": "research team",
        "date_of_decision": "2026-10-02",
    }


def _make_group(**fields):
    """A valid group with every data need, with the given fields added or replaced."""
    group = {
        **_make_decision(),
        "sources": {"survey": _make_value_source()},
        "data_needs": {short_name: _make_group_need() for short_name in SHORT_NAMES},
    }
    return {**group, **fields}


def _get_group_errors(group):
    """The problems of an arm file that holds this group as `consumption`."""
    return _get_errors(_build_test_schemas()[Scope.ARM], {"consumption": group})


def _get_group_need_errors(need):
    """The problems of an arm file whose group `consumption` holds this data need as
    `share`."""
    return _get_group_errors(_make_group(data_needs={"share": need}))


def test_fixture_arm_file_with_a_group_is_valid():
    """The sample arm file, which holds the group `consumption`, passes the arm schema."""
    content = _read_yaml(SAMPLE_INPUTS / "nigeria" / "wheat.yaml")
    # The file holds a group, and a data need that is not in a group
    assert set(content["consumption"]["data_needs"]) == set(SHORT_NAMES)
    assert "sources" in content["consumption"]
    assert "fortifiability" in content
    assert _get_errors(_build_test_schemas()[Scope.ARM], content) == []


def test_group_name_is_a_property_and_full_names_are_not():
    """The arm schema allows the key `consumption`, and not `consumption.share`."""
    arm_schema = _build_test_schemas()[Scope.ARM]
    assert "consumption" in arm_schema["properties"]
    for short_name in SHORT_NAMES:
        full_name = f"consumption.{short_name}"
        assert full_name not in arm_schema["properties"], full_name
        # A short name is not a top-level name either
        assert short_name not in arm_schema["properties"], short_name

    assert _get_errors(arm_schema, {"consumption": _make_group()}) == []
    # The full name is invalid with each body that is valid in another place
    assert _get_errors(arm_schema, {"consumption.share": _make_group_need()})
    assert _get_errors(arm_schema, {"consumption.share": _make_need()})
    assert _get_errors(arm_schema, {"consumption.share": _make_group()})


@pytest.mark.parametrize("name", ["median", "consumption.share", "fortifiability"])
def test_group_allows_only_the_short_names_of_its_data_needs(name):
    """An unknown name under `data_needs` of a group is invalid."""
    data_needs = {"share": _make_group_need()}
    assert _get_group_errors(_make_group(data_needs=data_needs)) == []
    # The body is valid, so only the name can make the group invalid
    data_needs[name] = _make_group_need()
    assert _get_group_errors(_make_group(data_needs=data_needs))


@pytest.mark.parametrize("short_name", SHORT_NAMES)
def test_no_data_need_of_a_group_is_required(short_name):
    """A group with one of its data needs is valid."""
    group = _make_group(data_needs={short_name: _make_group_need()})
    assert _get_group_errors(group) == []


@pytest.mark.parametrize("field", ["sources", "data_needs"])
def test_group_missing_a_required_field_is_invalid(field):
    """A group without `sources` or without `data_needs` is invalid."""
    group = _make_group()
    assert _get_group_errors(group) == []
    del group[field]
    assert _get_group_errors(group)


def test_group_with_empty_data_needs_is_invalid():
    """A group whose `data_needs` is empty is invalid."""
    assert _get_group_errors(_make_group()) == []
    assert _get_group_errors(_make_group(data_needs={}))


def test_group_without_decision_fields_is_valid():
    """A group can leave out `reason`, `decider` and `date_of_decision`."""
    # Each one alone
    for field in DECISION_FIELDS:
        group = _make_group()
        del group[field]
        assert _get_group_errors(group) == [], field
    # All three
    group = _make_group()
    for field in DECISION_FIELDS:
        del group[field]
    assert set(group) == {"sources", "data_needs"}
    assert _get_group_errors(group) == []


@pytest.mark.parametrize("field", ["compute_strategy", "parameters"])
def test_group_with_a_data_need_field_is_invalid(field):
    """A group with `compute_strategy` or `parameters` is invalid."""
    assert _get_group_errors(_make_group()) == []
    # The value is valid for the field in a data need, so only the field is wrong
    value = _make_group_need()[field]
    assert _get_group_errors(_make_group(**{field: value}))


def test_group_source_follows_the_source_rules():
    """A source of a group without `citation` is invalid."""
    source = _make_value_source()
    assert _get_group_errors(_make_group(sources={"survey": source})) == []
    del source["citation"]
    assert _get_group_errors(_make_group(sources={"survey": source}))
    # The other kinds of source are valid in a group too
    for valid_source in (_make_file_source(), _make_values_source()):
        assert _get_group_errors(_make_group(sources={"survey": valid_source})) == []


def test_data_need_in_a_group_with_sources_is_invalid():
    """A data need of a group that has `sources` is invalid."""
    assert _get_group_need_errors(_make_group_need()) == []
    # The sources are valid for a data need that is not in a group
    sources = {"survey": _make_value_source()}
    assert _get_group_need_errors(_make_group_need(sources=sources))


@pytest.mark.parametrize("field", ["compute_strategy", "parameters"])
def test_data_need_in_a_group_missing_a_required_field_is_invalid(field):
    """A data need of a group without `compute_strategy` or `parameters` is invalid."""
    # With every decision field, so only the missing field makes it invalid
    need = _make_group_need(**_make_decision())
    assert _get_group_need_errors(need) == []
    del need[field]
    assert _get_group_need_errors(need)


def test_data_need_in_a_group_without_decision_fields_is_valid():
    """A data need of a group can leave out the decision fields."""
    need = _make_group_need()
    assert not set(DECISION_FIELDS) & set(need)
    assert _get_group_need_errors(need) == []
    # It can also give each of them, alone or together
    for field, value in _make_decision().items():
        assert _get_group_need_errors(_make_group_need(**{field: value})) == [], field
    assert _get_group_need_errors(_make_group_need(**_make_decision())) == []


def test_data_need_in_a_group_with_an_unknown_compute_strategy_is_invalid():
    """A data need of a group must name one of the compute strategies."""
    for name in SAMPLE_STRATEGY_NAMES:
        need = _make_group_need(compute_strategy=name)
        assert _get_group_need_errors(need) == [], name
    assert "consumer_sdd" not in SAMPLE_STRATEGY_NAMES
    assert _get_group_need_errors(_make_group_need(compute_strategy="consumer_sdd"))


def test_group_written_as_a_data_need_is_invalid():
    """The fields of a plain data need under a group name are invalid."""
    arm_schema = _build_test_schemas()[Scope.ARM]
    # The same body is valid under the name of a data need that is not in a group
    assert _get_errors(arm_schema, {"fortifiability": _make_need()}) == []
    assert _get_errors(arm_schema, {"consumption": _make_group()}) == []
    assert _get_errors(arm_schema, {"consumption": _make_need()})
    # A group under the name of a data need that is not in a group is invalid too
    assert _get_errors(arm_schema, {"fortifiability": _make_group()})


def test_schemas_with_groups_do_not_depend_on_argument_order():
    """Kinds in another order give the same schemas."""
    # The kinds of the group `consumption` come first, and in the other order come last
    assert [kind.name for kind in TEST_KINDS[:3]] == [
        f"consumption.{short_name}" for short_name in SHORT_NAMES
    ]
    arms = [NIGERIA_WHEAT, NIGERIA_RICE]
    schemas = schema.build_schemas(TEST_KINDS, arms, SAMPLE_STRATEGY_NAMES)
    reordered = schema.build_schemas(TEST_KINDS[::-1], arms[::-1], SAMPLE_STRATEGY_NAMES)
    assert schemas == reordered
    # The group is in the schemas that the test compares
    assert "consumption" in schemas[Scope.ARM]["properties"]


# Where a lookup source may be

_FILE_OF_SCOPE = {
    Scope.ARM: ("nigeria/wheat.yaml", "fortifiability"),
    Scope.LOCATION: ("nigeria/location.yaml", "wealth_quintile_probabilities"),
    Scope.GLOBAL: ("global.yaml", "wheat_hb_effect"),
}
"""A file of each scope, and a data need that the file may hold."""

_ALLOWED_SCOPES = {
    "gates_foundation": {Scope.ARM, Scope.LOCATION},
    "dhs": {Scope.ARM, Scope.LOCATION},
    "hces": {Scope.ARM},
}
"""The scopes whose files may hold each lookup source."""


@pytest.mark.parametrize("scope", list(Scope))
@pytest.mark.parametrize("name", sorted(_ALLOWED_SCOPES))
def test_schema_and_loader_agree_on_where_a_lookup_source_may_be(name, scope):
    """A lookup source is allowed in the files of its scopes only, by the schema and by
    the loader. An hces source is per vehicle, so only an arm file may hold it."""
    assert set(_ALLOWED_SCOPES) == set(fields.LOOKUP_SOURCES)
    schemas = _build_test_schemas()
    display_path, need_name = _FILE_OF_SCOPE[scope]
    body = _make_lookup_source()
    problems = ProblemCollector()
    loader_accepts = validation.check_source(
        name=name, body=body, line=1, display_path=display_path, problems=problems
    )
    need = _make_need(parameters={"value": f"{name}.share"}, sources={name: body})
    schema_accepts = _get_errors(schemas[scope], {need_name: need}) == []
    expected = scope in _ALLOWED_SCOPES[name]
    assert (schema_accepts, loader_accepts) == (expected, expected)
    if name == "hces" and scope == Scope.LOCATION:
        assert [str(problem) for problem in problems.problems] == [
            "nigeria/location.yaml:1: source 'hces' looks its values up by vehicle, so it "
            "must be in an arm file, <location>/<vehicle>.yaml"
        ]
