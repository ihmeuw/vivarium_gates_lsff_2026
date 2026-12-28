"""Tests of the `microdata` section of a location file: the settings of its surveys."""

import dataclasses
import json
import shutil
from unittest import mock

import pandas as pd
import pytest
import yaml

from lsff_utils import config_utils
from lsff_utils.data_prep import arms, layout
from lsff_utils.data_prep.extract import microdata
from lsff_utils.data_prep.inputs import InputError, load_microdata_settings, validation
from lsff_utils.data_prep.inputs.errors import ProblemCollector
from lsff_utils.data_prep.layout import Scope
from tests.conftest import INDIA_RICE, NIGERIA_WHEAT, edit, load, load_error
from tests.test_inputs_schema import (
    COMMITTED_INPUTS_DIR,
    REAL_CONFIG_DIR,
    REPO_ROOT,
    _build_test_schemas,
    _get_errors,
)

NIGERIA = "nigeria/location.yaml"
INDIA = "india/location.yaml"
COMMITTED_EXTRACTS_DIR = REPO_ROOT / "0100_data_prep" / "extracts"

SECTION = """\
microdata:
  dhs:
    round: 2015-2016
    directory: /snfs1/DHS
    women: W.DTA
    births: B.DTA
    household_members: M.DTA
    households: H.DTA
    maternal_mortality: household_deaths
  hces:
    round: 2023-2024
    directory: /snfs1/HCES
    level_files:
      1: L1.TXT
      2: L2.TXT
      3: L3.TXT
      5: L5.TXT
      7: L7.TXT
      11: L11.TXT
"""
"""A valid section with every survey and every setting."""

HOUSEHOLDS = "    households: H.DTA\n"
METHOD = "    maternal_mortality: household_deaths\n"
FILE_BY_LEVEL = {level: f"L{level}.TXT" for level in (1, 2, 3, 5, 7, 11)}
LEVEL_FILES = "    level_files:\n" + "".join(
    f"      {level}: {file}\n" for level, file in FILE_BY_LEVEL.items()
)
HCES = f"  hces:\n    round: 2023-2024\n    directory: /snfs1/HCES\n{LEVEL_FILES}"


def _edit_section(*edits):
    """SECTION with each (old, new) edit made."""
    section = SECTION
    for old, new in edits:
        assert section.count(old) == 1, f"{old!r} is not in the section exactly once"
        section = section.replace(old, new)
    return section


def _replace_level_files(file_by_level):
    """SECTION with these level files, written on one line."""
    entries = ", ".join(f"{level}: {file}" for level, file in file_by_level.items())
    return _edit_section((LEVEL_FILES, f"    level_files: {{{entries}}}\n"))


DHS_SECTION = _edit_section(
    ("round: 2015-2016", "round: 2016"), (HOUSEHOLDS, ""), (METHOD, ""), (HCES, "")
)
"""A valid section with only the required settings of `dhs`, and a round that is a number."""

VALID_SECTIONS = [
    pytest.param(SECTION, id="every_setting"),
    pytest.param(DHS_SECTION, id="no_households_and_no_method"),
    pytest.param(
        _edit_section((HOUSEHOLDS, ""), ("household_deaths", "siblings")),
        id="siblings_without_households",
    ),
]


def _parse_section(section):
    """The settings of a section, by survey."""
    return yaml.safe_load(section)["microdata"]


def _add_section(inputs_dir, inputs_file, section=SECTION):
    """Add a section to the end of an inputs file. Return the number of lines before it."""
    path = inputs_dir / inputs_file
    text = path.read_text()
    path.write_text(text + section)
    return len(text.splitlines())


def _find_line(section, text):
    """The 1-based line of the first line of a section that starts with text."""
    lines = section.splitlines()
    return next(number for number, line in enumerate(lines, 1) if line.startswith(text))


def _load_settings(inputs_dir, configured_arms=(NIGERIA_WHEAT, INDIA_RICE)):
    """Load the microdata settings of the locations of these arms."""
    with mock.patch.object(arms, "get_configured_arms", return_value=list(configured_arms)):
        return load_microdata_settings(inputs_dir)


def _load_nigeria(inputs_dir):
    """Load the data needs of the Nigeria location file."""
    return load(inputs_dir, NIGERIA)


def _assert_has_problem(message, location, fragments):
    """Check that one problem of the message is at the location and has every fragment."""
    assert any(
        problem.startswith(f"{location}: ")
        and all(fragment in problem for fragment in fragments)
        for problem in message.splitlines()
    ), message


# load_microdata_settings


def test_settings_are_by_location_and_then_by_survey(inputs_dir):
    """The sections of two locations give `{location: {survey: settings}}`, with the settings
    as written, including integer `level_files` keys."""
    _add_section(inputs_dir, NIGERIA, SECTION)
    _add_section(inputs_dir, INDIA, DHS_SECTION)
    settings = _load_settings(inputs_dir)
    assert settings == {
        "nigeria": _parse_section(SECTION),
        "india": _parse_section(DHS_SECTION),
    }
    assert settings["nigeria"]["hces"]["level_files"] == FILE_BY_LEVEL


def test_settings_leave_out_locations_with_no_active_arm(inputs_dir):
    """A location whose arms are all `run_through: none` gives no settings, and a problem in
    its section is not reported. A location with one active arm and one inactive arm gives
    its settings."""
    _add_section(inputs_dir, NIGERIA, SECTION)
    _add_section(inputs_dir, INDIA, _edit_section(("  hces:", "  mics:")))
    configured_arms = [
        dataclasses.replace(INDIA_RICE, run_through="none"),
        dataclasses.replace(INDIA_RICE, vehicle="salt", run_through="none"),
        dataclasses.replace(NIGERIA_WHEAT, vehicle="rice", run_through="none"),
        NIGERIA_WHEAT,
    ]
    assert _load_settings(inputs_dir, configured_arms) == {"nigeria": _parse_section(SECTION)}


def test_location_without_microdata_section_gives_no_settings(inputs_dir):
    """A location file with data needs only, and an empty file, are left out."""
    # The sample Nigeria file has data needs and no section
    assert _load_nigeria(inputs_dir)
    (inputs_dir / INDIA).write_text("")
    assert _load_settings(inputs_dir) == {}


def test_location_without_a_file_gives_no_settings(inputs_dir):
    """A location with no `location.yaml` is left out and is not an error."""
    _add_section(inputs_dir, NIGERIA, SECTION)
    (inputs_dir / INDIA).unlink()
    assert _load_settings(inputs_dir) == {"nigeria": _parse_section(SECTION)}


def test_problem_in_a_data_need_does_not_stop_the_settings(inputs_dir):
    """The settings load from a file whose data need has an unknown field."""
    edit(inputs_dir / NIGERIA, "  reason: DHS share", "  resaon: DHS share")
    assert "unknown field 'resaon'" in load_error(inputs_dir, NIGERIA)
    _add_section(inputs_dir, NIGERIA, DHS_SECTION)
    assert _load_settings(inputs_dir) == {"nigeria": _parse_section(DHS_SECTION)}


def test_problems_of_every_location_are_reported_at_once(inputs_dir):
    """One InputError names a problem in the section of each of two locations."""
    unknown_survey = _edit_section(("  hces:", "  mics:"))
    missing_round = _edit_section(("    round: 2015-2016\n", ""))
    nigeria_line = _add_section(inputs_dir, NIGERIA, unknown_survey)
    nigeria_line += _find_line(unknown_survey, "  mics:")
    india_line = _add_section(inputs_dir, INDIA, missing_round)
    india_line += _find_line(missing_round, "  dhs:")
    with pytest.raises(InputError) as error:
        _load_settings(inputs_dir)
    message = str(error.value)
    _assert_has_problem(message, f"{NIGERIA}:{nigeria_line}", ["unknown survey 'mics'"])
    _assert_has_problem(message, f"{INDIA}:{india_line}", ["survey 'dhs' is missing 'round'"])


def test_location_file_that_is_not_a_mapping_is_an_error(inputs_dir):
    """A list at the top level raises an InputError that names the file."""
    (inputs_dir / INDIA).write_text("- microdata\n")
    with pytest.raises(InputError, match=INDIA):
        _load_settings(inputs_dir)


def test_problem_in_a_shared_location_file_is_reported_once(inputs_dir):
    """Two arms of one location share a location file, and a problem in its section is
    reported once."""
    nigeria_rice = dataclasses.replace(NIGERIA_WHEAT, vehicle="rice")
    _add_section(inputs_dir, NIGERIA, _edit_section(("  hces:", "  mics:")))
    with pytest.raises(InputError) as error:
        _load_settings(inputs_dir, [NIGERIA_WHEAT, nigeria_rice])
    assert str(error.value).count("unknown survey 'mics'") == 1


def test_location_file_that_is_not_valid_yaml_is_an_error(inputs_dir):
    """A location file with a YAML syntax error raises an InputError that names the file."""
    (inputs_dir / INDIA).write_text("microdata: [dhs\n")
    with pytest.raises(InputError, match=f"{INDIA} is not valid YAML"):
        _load_settings(inputs_dir)


# Problems in the section, which loading the settings reports


def _make_missing_case(survey, setting, text):
    """The problem case of a section that lacks a required setting, written as text."""
    # Both surveys have `round` and `directory`, but their values differ
    return pytest.param(
        _edit_section((text, "")),
        f"  {survey}:",
        [f"survey '{survey}' is missing '{setting}'"],
        id=f"{survey}_without_{setting}",
    )


LEVELS_MESSAGE = (
    "'level_files' of survey 'hces' must be a mapping of level number to file name, with "
    "exactly levels 1, 2, 3, 5, 7 and 11"
)

PROBLEM_CASES = [
    # The structure of the section
    pytest.param(
        "microdata: W.DTA\n", "microdata:", ["must be a mapping"], id="section_a_string"
    ),
    pytest.param(
        "microdata:\n- dhs\n", "microdata:", ["must be a mapping"], id="section_a_list"
    ),
    pytest.param("microdata:\n", "microdata:", ["must be a mapping"], id="section_empty"),
    pytest.param(
        "microdata:\n  dhs: W.DTA\n", "  dhs:", ["must be a mapping"], id="survey_a_string"
    ),
    pytest.param(
        _edit_section(("  hces:", "  mics:")),
        "  mics:",
        ["unknown survey 'mics'"],
        id="unknown_survey",
    ),
    pytest.param(
        _edit_section((HOUSEHOLDS, f"{HOUSEHOLDS}    men: MR.DTA\n")),
        "    men:",
        ["unknown field 'men' in survey 'dhs'"],
        id="unknown_setting",
    ),
    # The required settings
    _make_missing_case("dhs", "round", "    round: 2015-2016\n"),
    _make_missing_case("dhs", "directory", "    directory: /snfs1/DHS\n"),
    _make_missing_case("dhs", "women", "    women: W.DTA\n"),
    _make_missing_case("dhs", "births", "    births: B.DTA\n"),
    _make_missing_case("dhs", "household_members", "    household_members: M.DTA\n"),
    _make_missing_case("hces", "round", "    round: 2023-2024\n"),
    _make_missing_case("hces", "directory", "    directory: /snfs1/HCES\n"),
    _make_missing_case("hces", "level_files", LEVEL_FILES),
    # The types of the settings
    pytest.param(
        _edit_section(("round: 2015-2016", "round: [2015, 2016]")),
        "    round:",
        ["'round' of survey 'dhs' must be"],
        id="round_a_list",
    ),
    pytest.param(
        _edit_section(("women: W.DTA", "women: 5")),
        "    women:",
        ["'women' of survey 'dhs' must be"],
        id="women_a_number",
    ),
    pytest.param(
        _edit_section((LEVEL_FILES, "    level_files: L1.TXT\n")),
        "    level_files:",
        ["'level_files' of survey 'hces' must be"],
        id="level_files_a_string",
    ),
    # The level files are on one line, so the setting and its entry have the same line
    pytest.param(
        _replace_level_files({**FILE_BY_LEVEL, "one": "L1.TXT"}),
        "    level_files:",
        ["'level_files' of survey 'hces' must be"],
        id="level_files_key_not_an_integer",
    ),
    pytest.param(
        _replace_level_files({**FILE_BY_LEVEL, 1: 5}),
        "    level_files:",
        ["'level_files' of survey 'hces' must be"],
        id="level_files_value_not_a_string",
    ),
    pytest.param(
        _replace_level_files({}),
        "    level_files:",
        [LEVELS_MESSAGE],
        id="level_files_empty",
    ),
    pytest.param(
        _edit_section(("      5: L5.TXT\n", "")),
        "    level_files:",
        [LEVELS_MESSAGE],
        id="level_files_without_a_level",
    ),
    pytest.param(
        _replace_level_files({**FILE_BY_LEVEL, 4: "L4.TXT"}),
        "    level_files:",
        [LEVELS_MESSAGE],
        id="level_files_with_an_extra_level",
    ),
    # The method for maternal mortality
    pytest.param(
        _edit_section(("household_deaths", "neighbors")),
        "    maternal_mortality:",
        ["'maternal_mortality' of survey 'dhs' must be"],
        id="unknown_method",
    ),
    pytest.param(
        _edit_section((HOUSEHOLDS, "")),
        "    maternal_mortality:",
        ["household_deaths", "households"],
        id="household_deaths_without_households",
    ),
]
"""Sections with one problem each: the section, the start of the line that the problem is
at, and fragments of the message."""

LOADER_ONLY_CASES = (
    "level_files_key_not_an_integer",
    "level_files_empty",
    "level_files_without_a_level",
    "level_files_with_an_extra_level",
)
"""The problem cases that the schema does not check, by id."""


@pytest.mark.parametrize("section, key_text, fragments", PROBLEM_CASES)
def test_problem_in_the_section_reports_file_line_and_fix(
    inputs_dir, section, key_text, fragments
):
    """Each case raises an InputError with the file, the line and the problem: a section
    that is not a mapping of mappings, an unknown survey, an unknown setting, each missing
    required setting of each survey, a setting of the wrong type, `level_files` with a key
    that is not an integer or a value that is not a string, `level_files` that is empty,
    lacks a level or has an extra level, an unknown `maternal_mortality` method, and
    `household_deaths` without `households`."""
    line = _add_section(inputs_dir, NIGERIA, section) + _find_line(section, key_text)
    with pytest.raises(InputError) as error:
        _load_settings(inputs_dir)
    _assert_has_problem(str(error.value), f"{NIGERIA}:{line}", fragments)


@pytest.mark.parametrize("section", VALID_SECTIONS)
def test_optional_dhs_settings_can_be_left_out(inputs_dir, section):
    """A `dhs` survey with no `households` and no `maternal_mortality` is valid, and so is
    `siblings` with no `households`."""
    _add_section(inputs_dir, NIGERIA, section)
    settings = _load_settings(inputs_dir)
    assert settings["nigeria"]["dhs"] == _parse_section(section)["dhs"]
    assert _load_nigeria(inputs_dir)


# load_inputs


def test_microdata_is_not_a_data_need(inputs_dir):
    """A location file with a valid section gives the same data needs as without it."""
    expected = _load_nigeria(inputs_dir)
    assert expected
    _add_section(inputs_dir, NIGERIA)
    actual = _load_nigeria(inputs_dir)
    assert list(actual) == list(expected)
    for name, need in expected.items():
        assert set(actual[name].parameters) == set(need.parameters), name
        for parameter_name, parameter in need.parameters.items():
            actual_table = actual[name].parameters[parameter_name].table
            pd.testing.assert_frame_equal(actual_table, parameter.table)


def test_problem_in_the_section_does_not_stop_the_data_needs(inputs_dir):
    """The data needs load from a location file whose section has an unknown survey."""
    expected = _load_nigeria(inputs_dir)
    _add_section(inputs_dir, NIGERIA, SECTION.replace("  dhs:", "  dsh:"))
    with pytest.raises(InputError):
        _load_settings(inputs_dir)
    assert list(_load_nigeria(inputs_dir)) == list(expected)


@pytest.mark.parametrize("inputs_file", [NIGERIA_WHEAT.file, "global.yaml"])
def test_microdata_in_another_file_says_where_it_belongs(inputs_dir, inputs_file):
    """The section in an arm file or in `global.yaml` is an error at its line that says it
    belongs in `<location>/location.yaml`."""
    line = _add_section(inputs_dir, inputs_file) + 1
    _assert_has_problem(
        load_error(inputs_dir, inputs_file),
        f"{inputs_file}:{line}",
        ["'microdata' belongs in <location>/location.yaml"],
    )


# JSON Schema


def _get_schema_errors(section, scope=Scope.LOCATION):
    """The problems that the schema of a scope finds in a file with only this section."""
    # An editor reads every key as a string, as JSON does
    content = json.loads(json.dumps(yaml.safe_load(section)))
    return _get_errors(_build_test_schemas()[scope], content)


def test_only_the_location_schema_allows_microdata():
    """The location schema accepts a valid section. The arm and global schemas reject it."""
    assert _get_schema_errors(SECTION, Scope.LOCATION) == []
    assert _get_schema_errors(SECTION, Scope.ARM)
    assert _get_schema_errors(SECTION, Scope.GLOBAL)


@pytest.mark.parametrize(
    "section, loader_expected, schema_expected",
    [
        *[pytest.param(*case.values, True, True, id=case.id) for case in VALID_SECTIONS],
        *[
            pytest.param(case.values[0], False, case.id in LOADER_ONLY_CASES, id=case.id)
            for case in PROBLEM_CASES
        ],
    ],
)
def test_schema_and_loader_agree_on_microdata(section, loader_expected, schema_expected):
    """For valid sections and for each problem above, the location schema and
    `validation.check_microdata` agree, except on the levels of `level_files`, which only
    the loader checks."""
    # The collector is not used as a context manager, so it raises no InputError
    problems = ProblemCollector()
    loader_accepts = validation.check_microdata(
        display_path=NIGERIA, body=_parse_section(section), line=1, problems=problems
    )
    schema_errors = _get_schema_errors(section)
    assert loader_accepts == loader_expected, problems.problems
    assert loader_accepts == (problems.count == 0)
    assert (schema_errors == []) == schema_expected, schema_errors


# The committed files


@pytest.fixture
def real_arms(monkeypatch):
    """Read the arm list of this checkout, which the installed package may not be in."""
    monkeypatch.setattr(config_utils, "CONFIG_DIR", REAL_CONFIG_DIR)


def test_committed_settings_match_the_committed_extracts(real_arms):
    """The settings in `0100_data_prep/inputs/` are the ones that the committed records hold,
    so nothing is extracted again. The committed extracts and records of each active location
    are exactly the ones of the surveys that it configures."""
    settings = load_microdata_settings(COMMITTED_INPUTS_DIR)
    assert _list_needed_extractions(settings) == []
    expected = {
        get_file(survey, location)
        for location, settings_by_survey in settings.items()
        for survey in settings_by_survey
        for get_file in (layout.get_microdata_extract_file, layout.get_microdata_record_file)
    }
    committed = {
        str(path.relative_to(COMMITTED_EXTRACTS_DIR))
        for path in COMMITTED_EXTRACTS_DIR.glob("*/*")
        if path.parent.name in settings
    }
    assert committed == expected


def test_changed_setting_marks_only_its_survey_and_location_as_changed(tmp_path, real_arms):
    """In a copy of the committed inputs, a new Nigeria DHS round changes the settings of
    `dhs` in Nigeria, and of no other survey and location."""
    copied_inputs_dir = tmp_path / "inputs"
    shutil.copytree(COMMITTED_INPUTS_DIR, copied_inputs_dir)
    edit(copied_inputs_dir / NIGERIA, "round: 2023-2024", "round: 2030")
    assert _list_needed_extractions(load_microdata_settings(copied_inputs_dir)) == [
        ("dhs", "nigeria")
    ]


def _list_needed_extractions(settings):
    """The (survey, location) pairs that need an extraction, given the committed records."""
    return [
        (survey, location)
        for location, settings_by_survey in settings.items()
        for survey, survey_settings in settings_by_survey.items()
        if microdata.needs_extraction(
            survey, location, survey_settings, COMMITTED_EXTRACTS_DIR
        )
    ]


def test_config_has_no_microdata_block():
    """`0050_config/config.yaml` has no `microdata` key."""
    config = yaml.safe_load((REAL_CONFIG_DIR / "config.yaml").read_text())
    assert config
    assert "microdata" not in config
