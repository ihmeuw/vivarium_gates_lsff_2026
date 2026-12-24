"""Each case breaks one thing in the valid sample inputs and returns where the error should
point: the file, the line (None when it is not checked) and a fragment of the message."""

import pytest

from tests.conftest import edit, line_of, load_error, use_lookup

WHEAT = "nigeria/wheat.yaml"
NEEDS_ONE_KIND = "source 'assumed_all' needs exactly one of value, values, file"
CASES = []


def case(function):
    CASES.append(pytest.param(function, id=function.__name__))
    return function


def append(path, text):
    path.write_text(path.read_text() + text)


# Structure


@case
def duplicate_key(inputs):
    path = inputs / WHEAT
    first = line_of(path, "fortifiability:")
    append(path, "\nfortifiability:\n  reason: again\n")
    return (
        WHEAT,
        line_of(path, "fortifiability:", 2),
        f"duplicate key 'fortifiability', also at line {first}",
    )


@case
def alias(inputs):
    path = inputs / WHEAT
    edit(path, "citation: NFCMS 2021, Table 177", "citation: &nfcms NFCMS 2021, Table 177")
    edit(path, "citation: Nigeria flour fortification standard", "citation: *nfcms")
    return WHEAT, line_of(path, "citation: *nfcms"), "aliases (*nfcms) are not allowed"


@case
def merge_key(inputs):
    path = inputs / WHEAT
    reason = "  reason: All wheat flour in Nigeria is industrially milled\n"
    edit(path, reason, reason + "  <<: {decider: someone}\n")
    return WHEAT, line_of(path, "<<:"), "merge keys (<<) are not allowed"


@case
def invalid_yaml(inputs):
    edit(inputs / WHEAT, "    value: assumed_all", "    value: [assumed_all")
    return WHEAT, None, "is not valid YAML"


@case
def top_level_not_a_mapping(inputs):
    (inputs / "global.yaml").write_text("- wheat_hb_effect\n- 2.08\n")
    return "global.yaml", 1, "must be a mapping of data needs"


@case
def unknown_data_need(inputs):
    path = inputs / WHEAT
    edit(path, "fortifiability:", "fortifyability:")
    return WHEAT, line_of(path, "fortifyability:"), "unknown data need 'fortifyability'"


@case
def data_need_in_the_wrong_file(inputs):
    path = inputs / WHEAT
    append(path, "\nwheat_hb_effect:\n  reason: misplaced\n")
    return (
        WHEAT,
        line_of(path, "wheat_hb_effect:"),
        "'wheat_hb_effect' belongs in global.yaml",
    )


@case
def unknown_data_need_field(inputs):
    path = inputs / WHEAT
    edit(path, "  reason: All wheat flour", "  resaon: All wheat flour")
    return (
        WHEAT,
        line_of(path, "resaon:"),
        "unknown field 'resaon' in data need 'fortifiability'",
    )


@case
def unknown_source_field(inputs):
    path = inputs / WHEAT
    edit(
        path,
        "      citation: Research team assumption",
        "      cite: Research team assumption",
    )
    return WHEAT, line_of(path, "cite:"), "unknown field 'cite' in source 'assumed_all'"


@case
def missing_data_need_field(inputs):
    path = inputs / WHEAT
    edit(path, "  reason: All wheat flour in Nigeria is industrially milled\n", "")
    return (
        WHEAT,
        line_of(path, "fortifiability:"),
        "data need 'fortifiability' is missing 'reason'",
    )


@case
def missing_citation(inputs):
    path = inputs / WHEAT
    edit(path, "      citation: Research team assumption\n", "")
    return WHEAT, line_of(path, "assumed_all:"), "source 'assumed_all' is missing 'citation'"


@case
def parameters_not_a_mapping(inputs):
    path = inputs / WHEAT
    edit(path, "  parameters:\n    value: assumed_all", "  parameters: assumed_all")
    return (
        WHEAT,
        line_of(path, "parameters: assumed_all"),
        "'parameters' of data need 'fortifiability' must be a mapping",
    )


# Sources


@case
def source_with_no_kind(inputs):
    path = inputs / WHEAT
    edit(path, "      value: 1.0\n", "")
    return (
        WHEAT,
        line_of(path, "assumed_all:"),
        NEEDS_ONE_KIND,
    )


@case
def source_with_two_kinds(inputs):
    path = inputs / WHEAT
    edit(path, "      value: 1.0", "      value: 1.0\n      file: nigeria_u5_mean.csv")
    return (
        WHEAT,
        line_of(path, "assumed_all:"),
        NEEDS_ONE_KIND,
    )


@case
def lookup_name_as_a_source_field(inputs):
    path = inputs / WHEAT
    edit(path, "      value: 1.0", "      value: 1.0\n      hces:\n        metric: share")
    return WHEAT, line_of(path, "hces:"), "unknown field 'hces' in source 'assumed_all'"


def _get_lookup_value_line(path, source="gates_foundation"):
    """The line of the key of the one value of the lookup source that `use_lookup` writes."""
    # The value's key is two lines below the source's key, after `values:`. Other lines
    # of the file also hold `value:` with the same indent
    return line_of(path, f"    {source}:") + 2


@case
def lookup_with_no_matching_row(inputs):
    path = use_lookup(inputs, ["metric: reach", "units: proportion"])
    return (
        WHEAT,
        _get_lookup_value_line(path),
        "source 'gates_foundation': no row of the extract has location nigeria, "
        "vehicle wheat, year current, metric reach",
    )


@case
def lookup_with_empty_value(inputs):
    path = use_lookup(
        inputs, ["metric: fortifiable", "wealth_quintile: total", "units: proportion"]
    )
    return (
        WHEAT,
        _get_lookup_value_line(path),
        "has no value in Burden x Vehicle Matrix!Z9 ('40% (2022)')",
    )


@case
def lookup_with_two_rows_for_one_value(inputs):
    path = use_lookup(
        inputs, ["metric: compliance", "wealth_quintile: total", "units: proportion"]
    )
    return (
        WHEAT,
        _get_lookup_value_line(path),
        "metric compliance, wealth_quintile total has no dimension columns but 2 rows: "
        "Burden x Vehicle Matrix!X9 ('0.05'), Nigeria (stratified)!X30 ('50%')",
    )


@case
def lookup_with_partly_blank_ages(inputs):
    path = use_lookup(inputs, ["metric: partly_blank_ages", "units: proportion"], "hces")
    return (
        WHEAT,
        _get_lookup_value_line(path, "hces"),
        "metric partly_blank_ages has rows with and without age_start: sex female, "
        "age_start 0.0, age_end 5.0, wealth_quintile 1, value 2; sex female, age_start "
        "0.0, age_end 5.0, wealth_quintile 2, value 3; sex female, age_start 0.0, age_end "
        "5.0, wealth_quintile 3, value 4; sex female, age_start 0.0, age_end 5.0, "
        "wealth_quintile 4, value 5; sex female, age_start 0.0, age_end 5.0, "
        "wealth_quintile 5, value 6; and 5 more",
    )


@case
def extract_row_with_one_age(inputs):
    extract = inputs.parent / "extracts" / "nigeria" / "hces_long.csv"
    edit(extract, "Female,0.0,5.0,", "Female,0.0,,")
    path = use_lookup(
        inputs, ["metric: vehicle_consumption_amount_sd", "units: proportion"], "hces"
    )
    return (
        WHEAT,
        _get_lookup_value_line(path, "hces"),
        "metric vehicle_consumption_amount_sd has rows with and without age_end",
    )


@case
def extract_row_with_an_age_that_is_not_a_number(inputs):
    extract = inputs.parent / "extracts" / "nigeria" / "hces_long.csv"
    edit(extract, "Female,0.0,5.0,", "Female,zero,5.0,")
    path = use_lookup(
        inputs, ["metric: vehicle_consumption_amount_sd", "units: proportion"], "hces"
    )
    return (
        WHEAT,
        _get_lookup_value_line(path, "hces"),
        "metric vehicle_consumption_amount_sd has age_start values that are not numbers "
        "['zero']",
    )


@case
def lookup_with_more_than_one_pregnant_value(inputs):
    path = use_lookup(
        inputs, ["metric: hemoglobin_mean_disparities", "units: proportion"], "dhs"
    )
    return (
        WHEAT,
        _get_lookup_value_line(path, "dhs"),
        "metric hemoglobin_mean_disparities has more than one pregnant value "
        "['not_pregnant', 'pregnant']; add a 'pregnant' filter",
    )


@case
def microdata_lookup_with_no_matching_row(inputs):
    path = use_lookup(
        inputs,
        ["metric: hemoglobin_mean_disparities", "sex: other", "units: proportion"],
        "dhs",
    )
    return (
        WHEAT,
        _get_lookup_value_line(path, "dhs"),
        "source 'dhs': no row of the extract has location nigeria, vehicle wheat, "
        "metric hemoglobin_mean_disparities, sex other",
    )


@case
def lookup_with_no_extract(inputs):
    (inputs.parent / "extracts" / "gates_foundation_long.csv").unlink()
    path = use_lookup(inputs, ["metric: coverage", "units: proportion"])
    return (
        WHEAT,
        _get_lookup_value_line(path),
        "extract 'gates_foundation_long.csv' does not exist",
    )


@case
def microdata_lookup_with_no_extract_of_its_location(inputs):
    """A Nigeria lookup with no `nigeria/dhs_long.csv` is a problem whose message has
    "extract 'nigeria/dhs_long.csv' does not exist", even if `india/dhs_long.csv` exists."""
    extracts = inputs.parent / "extracts"
    (extracts / "nigeria" / "dhs_long.csv").rename(extracts / "india" / "dhs_long.csv")
    path = use_lookup(
        inputs,
        ["metric: maternal_disorders_incidence_disparities", "units: proportion"],
        "dhs",
    )
    return (
        WHEAT,
        _get_lookup_value_line(path, "dhs"),
        "extract 'nigeria/dhs_long.csv' does not exist",
    )


@case
def lookup_with_unknown_filter(inputs):
    path = use_lookup(
        inputs, ["metric: coverage", "stratum_type: national", "units: proportion"]
    )
    return (
        WHEAT,
        line_of(path, "stratum_type:"),
        "unknown field 'stratum_type' in value 'value' of source 'gates_foundation'",
    )


@case
def lookup_with_no_metric(inputs):
    path = use_lookup(inputs, ["year: current", "units: proportion"])
    return (
        WHEAT,
        _get_lookup_value_line(path),
        "value 'value' of source 'gates_foundation' is missing 'metric'",
    )


@case
def gates_lookup_with_a_microdata_filter(inputs):
    path = use_lookup(inputs, ["metric: coverage", "sex: female", "units: proportion"])
    return (
        WHEAT,
        line_of(path, "sex: female"),
        "unknown field 'sex' in value 'value' of source 'gates_foundation'",
    )


@case
def microdata_lookup_with_a_gates_filter(inputs):
    path = use_lookup(
        inputs, ["metric: vehicle_consumption_any", "year: 2035", "units: proportion"], "hces"
    )
    return (
        WHEAT,
        line_of(path, "year: 2035"),
        "unknown field 'year' in value 'value' of source 'hces'",
    )


@case
def hces_lookup_with_a_pregnant_filter(inputs):
    path = use_lookup(
        inputs,
        ["metric: vehicle_consumption_any", "pregnant: pregnant", "units: proportion"],
        "hces",
    )
    return (
        WHEAT,
        line_of(path, "pregnant: pregnant"),
        "unknown field 'pregnant' in value 'value' of source 'hces'",
    )


@case
def lookup_with_no_units(inputs):
    path = use_lookup(inputs, ["metric: coverage"])
    return (
        WHEAT,
        _get_lookup_value_line(path),
        "value 'value' of source 'gates_foundation' is missing 'units'",
    )


@case
def lookup_with_unknown_unit(inputs):
    path = use_lookup(inputs, ["metric: coverage", "units: percentish"])
    return WHEAT, _get_lookup_value_line(path), "unknown unit 'percentish'"


@case
def lookup_with_a_value_on_the_source(inputs):
    path = use_lookup(inputs, ["metric: coverage", "units: proportion"])
    edit(path, "    gates_foundation:\n", "    gates_foundation:\n      value: 1.0\n")
    return (
        WHEAT,
        line_of(path, "      value: 1.0"),
        "unknown field 'value' in source 'gates_foundation'",
    )


@case
def lookup_in_global_file(inputs):
    path = inputs / "global.yaml"
    edit(path, "    value: meta_analysis", "    value: gates_foundation.value")
    edit(
        path,
        "    meta_analysis:\n      citation: Fortification effect meta-analysis, Table 2\n"
        "      value: 2.08\n      units: g/L\n",
        "    gates_foundation:\n      values:\n        value:\n"
        "          metric: coverage\n          units: proportion\n",
    )
    return (
        "global.yaml",
        line_of(path, "gates_foundation:"),
        "source 'gates_foundation' looks its values up by location, "
        "so it cannot be in global.yaml",
    )


@case
def lookup_with_no_values(inputs):
    path = inputs / WHEAT
    edit(path, "    value: assumed_all", "    value: gates_foundation.value")
    edit(path, "    assumed_all:", "    gates_foundation:")
    return WHEAT, line_of(path, "gates_foundation:"), "is missing 'values'"


# Parameters


@case
def unknown_compute_strategy(inputs):
    path = inputs / WHEAT
    # The compute strategy of `fortifiability`, a data need that is not in a group
    edit(
        path,
        "  compute_strategy: identity\n  parameters:\n    value: assumed_all",
        "  compute_strategy: identityy\n  parameters:\n    value: assumed_all",
    )
    return WHEAT, line_of(path, "identityy"), "unknown compute strategy 'identityy'"


@case
def parameters_do_not_match_strategy(inputs):
    path = inputs / WHEAT
    edit(path, "        survey_sd: nfcms_2021.sd\n", "")
    return (
        WHEAT,
        # The `parameters` of `consumption.sd`, after those of its `share` and `mean`
        line_of(path, "      parameters:", 3),
        "compute strategy 'consumer_sd' takes parameters ['mean', 'share', 'survey_sd'], "
        "got ['mean', 'share']",
    )


@case
def identity_parameter_is_not_value(inputs):
    path = inputs / WHEAT
    edit(path, "        value: nfcms_u5_mean\n", "        mean: nfcms_u5_mean\n")
    return (
        WHEAT,
        # The `parameters` of `u5_consumption.mean`, the line above its parameter
        line_of(path, "        mean: nfcms_u5_mean") - 1,
        "identity takes one parameter, 'value', for 'u5_consumption.mean', got ['mean']",
    )


@case
def parameter_names_missing_source(inputs):
    path = inputs / WHEAT
    edit(path, "    value: assumed_all", "    value: assumed")
    return (
        WHEAT,
        line_of(path, "value: assumed"),
        "parameter 'value' names source 'assumed' that does not exist",
    )


@case
def parameter_names_whole_named_set(inputs):
    path = inputs / WHEAT
    edit(path, "        mean: nfcms_2021.mean", "        mean: nfcms_2021")
    return (
        WHEAT,
        line_of(path, "        mean: nfcms_2021"),
        "parameter 'mean' names the named set 'nfcms_2021'; name one of its values, "
        "such as 'nfcms_2021.mean'",
    )


@case
def dot_on_single_value_source(inputs):
    path = inputs / WHEAT
    edit(path, "    value: assumed_all", "    value: assumed_all.share")
    return (
        WHEAT,
        line_of(path, "value: assumed_all.share"),
        "source 'assumed_all' has no named values",
    )


@case
def unknown_named_value(inputs):
    path = inputs / WHEAT
    edit(path, "        survey_sd: nfcms_2021.sd", "        survey_sd: nfcms_2021.median")
    return (
        WHEAT,
        line_of(path, "nfcms_2021.median"),
        "source 'nfcms_2021' has no value 'median'",
    )


# Required data needs and arms


@case
def missing_required_data_need(inputs):
    path = inputs / WHEAT
    text = path.read_text()
    start = text.index("fortifiability:")
    end = text.index("iron_baseline_concentration:")
    path.write_text(text[:start] + text[end:])
    return WHEAT, 1, "missing data need 'fortifiability', required for nigeria wheat"


@case
def empty_file_misses_required_data_needs(inputs):
    (inputs / WHEAT).write_text("")
    return WHEAT, 1, "missing data need 'fortifiability', required for nigeria wheat"


@case
def missing_arm_file(inputs):
    (inputs / WHEAT).unlink()
    return WHEAT, 1, "does not exist; it is required for arm nigeria wheat"


# Units and values


@case
def unknown_unit(inputs):
    path = inputs / WHEAT
    edit(path, "      units: proportion", "      units: furlongs")
    return WHEAT, line_of(path, "assumed_all:"), "unknown unit 'furlongs'"


@case
def missing_units(inputs):
    path = inputs / WHEAT
    edit(path, "      units: proportion\n", "")
    return WHEAT, line_of(path, "assumed_all:"), "source 'assumed_all' is missing 'units'"


@case
def named_value_missing_units(inputs):
    path = inputs / WHEAT
    edit(path, '          units: "%"\n', "")
    return (
        WHEAT,
        line_of(path, "        share:"),
        "value 'share' of source 'nfcms_2021' is missing 'units'",
    )


@case
def units_on_a_named_set(inputs):
    path = inputs / WHEAT
    edit(path, "      values:\n", "      units: g/day\n      values:\n")
    return (
        WHEAT,
        line_of(path, "      units: g/day"),
        "'units' of source 'nfcms_2021' goes under each of its values",
    )


@case
def source_that_no_parameter_names_is_checked(inputs):
    path = inputs / WHEAT
    edit(path, "      citation: Example survey, Table 4\n", "")
    return (
        WHEAT,
        line_of(path, "other_survey:"),
        "source 'other_survey' is missing 'citation'",
    )


@case
def unknown_unit_on_a_source_that_no_parameter_names(inputs):
    path = inputs / WHEAT
    edit(
        path,
        "      value: 30.1\n      units: g/day\n",
        "      value: 30.1\n      units: ells\n",
    )
    return WHEAT, line_of(path, "other_survey:"), "source 'other_survey': unknown unit 'ells'"


@case
def named_set_with_no_values(inputs):
    path = inputs / WHEAT
    text = path.read_text()
    start = text.index("      values:\n")
    end = text.index("    other_survey:")
    path.write_text(text[:start] + "      values: {}\n" + text[end:])
    return (
        WHEAT,
        line_of(path, "      values: {}"),
        "'values' of source 'nfcms_2021' is empty; give at least one value",
    )


@case
def named_value_with_unknown_field(inputs):
    path = inputs / WHEAT
    edit(path, '          units: "%"', '          units: "%"\n          note: rounded')
    return (
        WHEAT,
        line_of(path, "note: rounded"),
        "unknown field 'note' in value 'share' of source 'nfcms_2021'",
    )


@case
def named_value_that_is_not_a_mapping(inputs):
    path = inputs / WHEAT
    edit(
        path,
        "        mean:\n"
        "          file: nigeria_wheat_mean.csv\n"
        "          units: g/day\n",
        "        mean: 39.0\n",
    )
    return (
        WHEAT,
        line_of(path, "      values:"),
        "'values' of source 'nfcms_2021' must be a mapping of value name to its value and "
        "units",
    )


@case
def unit_that_cannot_convert(inputs):
    path = inputs / WHEAT
    edit(path, '          units: "%"', "          units: g/day")
    return (
        WHEAT,
        line_of(path, "        share:"),
        "gives 'share' in g/day, but compute strategy 'consumer_sd' expects proportion for "
        "parameter 'share'",
    )


@case
def identity_value_in_another_unit(inputs):
    path = inputs / WHEAT
    edit(path, "      units: proportion", '      units: "%"')
    return (
        WHEAT,
        line_of(path, "assumed_all:"),
        "data need 'fortifiability' uses identity, which does not convert units, so it must "
        "be given in proportion",
    )


@case
def value_that_is_a_mapping(inputs):
    path = inputs / WHEAT
    edit(path, "      value: 40\n", "      value: {intervention: 40}\n")
    return (
        WHEAT,
        line_of(path, "value: {intervention: 40}"),
        "'value' of source 'nfcms_2021' must be a finite number; give a table in a CSV "
        "with 'file'",
    )


@case
def named_value_that_is_a_mapping(inputs):
    path = inputs / WHEAT
    edit(path, "file: nigeria_wheat_sd.csv", "value: {1: 13.26, total: 32.44}")
    return (
        WHEAT,
        line_of(path, "value: {1: 13.26, total: 32.44}"),
        "'value' of value 'sd' of source 'nfcms_2021' must be a finite number; give a "
        "table in a CSV with 'file'",
    )


@case
def value_that_is_not_finite(inputs):
    path = inputs / WHEAT
    edit(path, "      value: 40\n", "      value: .nan\n")
    return (
        WHEAT,
        line_of(path, "value: .nan"),
        "'value' of source 'nfcms_2021' must be a finite number",
    )


@case
def baseline_by_scenario(inputs):
    path = inputs / WHEAT
    edit(path, "      value: 40\n", "      file: baseline_by_scenario.csv\n")
    (inputs / "data" / "baseline_by_scenario.csv").write_text(
        "scenario,value\nintervention,40\n"
    )
    return (
        WHEAT,
        # The parameter of `iron_baseline_concentration`. The first match is the parameter
        # `value: nfcms_2021.mean` of `consumption.mean`.
        line_of(path, "    value: nfcms_2021", 2),
        "'iron_baseline_concentration' does not vary by scenario",
    )


@case
def parameters_disagree_on_a_dimension(inputs):
    path = inputs / WHEAT
    edit(path, "file: nigeria_u5_sd.csv", "file: female_sd.csv")
    (inputs / "data" / "female_sd.csv").write_text(
        "sex,age_start,age_end,value\nfemale,0,5,54.8\nfemale,5,15,54.8\n"
    )
    return (
        WHEAT,
        line_of(path, "sd: nfcms_u5_sd"),
        "'sd' has sex entries ['female'] but 'mean' has ['female', 'male']",
    )


# Files


def _point_u5_mean_at(inputs, relative_path, contents=None):
    path = inputs / WHEAT
    edit(path, "file: nigeria_u5_mean.csv", f"file: {relative_path}")
    if contents is not None:
        target = inputs / "data" / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(contents)
    return line_of(path, "nfcms_u5_mean:")


@case
def file_does_not_exist(inputs):
    line = _point_u5_mean_at(inputs, "missing.csv")
    return WHEAT, line, "file 'missing.csv' does not exist in data/"


@case
def file_with_the_data_folder_in_its_path(inputs):
    line = _point_u5_mean_at(inputs, "data/nigeria_u5_mean.csv")
    return WHEAT, line, "file 'data/nigeria_u5_mean.csv' does not exist in data/"


@case
def file_outside_data_folder(inputs):
    line = _point_u5_mean_at(inputs, "../nigeria/wheat.yaml")
    return WHEAT, line, "file '../nigeria/wheat.yaml' must be a path inside data/"


@case
def file_with_an_absolute_path(inputs):
    line = _point_u5_mean_at(inputs, "/etc/hosts")
    return WHEAT, line, "file '/etc/hosts' must be a path inside data/"


@case
def file_without_value_column(inputs):
    line = _point_u5_mean_at(inputs, "x.csv", "sex,age_start,age_end,mean\nfemale,0,5,27.1\n")
    return WHEAT, line, "file 'x.csv' has no 'value' column"


@case
def file_with_unknown_dimension(inputs):
    line = _point_u5_mean_at(inputs, "x.csv", "sex,age,value\nfemale,0,27.1\n")
    return WHEAT, line, "file 'x.csv' has unknown dimension columns ['age']"


@case
def file_missing_combinations(inputs):
    contents = (
        "sex,age_start,age_end,value\n" "female,0,5,27.1\nfemale,5,15,32.7\nmale,0,5,28.0\n"
    )
    line = _point_u5_mean_at(inputs, "x.csv", contents)
    return WHEAT, line, "file 'x.csv' is missing combinations"


@case
def file_with_one_age_column(inputs):
    contents = "sex,age_start,value\nfemale,0,27.1\nmale,0,28.0\n"
    line = _point_u5_mean_at(inputs, "x.csv", contents)
    return WHEAT, line, "file 'x.csv' has age_start without the other age column"


@case
def file_repeating_combinations(inputs):
    contents = "sex,value\nfemale,27.1\nfemale,27.2\nmale,28.0\n"
    line = _point_u5_mean_at(inputs, "x.csv", contents)
    return WHEAT, line, "file 'x.csv' repeats combinations"


@case
def file_missing_wealth_quintiles(inputs):
    contents = "wealth_quintile,value\n1,16.1\n2,23.4\n"
    line = _point_u5_mean_at(inputs, "x.csv", contents)
    return (
        WHEAT,
        line,
        "file 'x.csv' is missing wealth quintiles ['3', '4', '5']",
    )


@case
def file_with_non_numeric_values(inputs):
    contents = "sex,value\nfemale,27.1\nmale,high\n"
    line = _point_u5_mean_at(inputs, "x.csv", contents)
    return WHEAT, line, "file 'x.csv' has non-numeric values"


@pytest.mark.parametrize("break_inputs", CASES)
def test_bad_inputs_report_file_line_and_fix(inputs_dir, break_inputs):
    path, line, fragment = break_inputs(inputs_dir)
    message = load_error(inputs_dir, path)
    assert fragment in message
    location = f"{path}:{line}: " if line is not None else f"{path}:"
    matching = [problem for problem in message.splitlines() if fragment in problem]
    assert any(problem.startswith(location) for problem in matching), message


def test_every_problem_of_a_stage_is_reported_at_once(inputs_dir):
    edit(
        inputs_dir / WHEAT, "compute_strategy: consumer_sd", "compute_strategy: consumer_sdd"
    )
    edit(inputs_dir / WHEAT, "fortifiability:", "fortifyability:")
    message = load_error(inputs_dir)
    assert "unknown compute strategy 'consumer_sdd'" in message
    assert "unknown data need 'fortifyability'" in message


def test_a_later_stage_does_not_run_after_a_stage_fails(inputs_dir):
    path = inputs_dir / WHEAT
    edit(path, "compute_strategy: consumer_sd", "compute_strategy: consumer_sdd")
    _point_u5_mean_at(inputs_dir, "missing.csv")
    message = load_error(inputs_dir)
    assert "unknown compute strategy 'consumer_sdd'" in message
    assert "does not exist" not in message


def test_a_data_need_with_a_bad_field_is_not_also_reported_missing(inputs_dir):
    edit(
        inputs_dir / WHEAT,
        "  reason: All wheat flour in Nigeria is industrially milled\n",
        "",
    )
    message = load_error(inputs_dir)
    assert "data need 'fortifiability' is missing 'reason'" in message
    assert "missing data need 'fortifiability'" not in message


def test_a_file_that_is_not_a_mapping_has_no_missing_data_needs(inputs_dir):
    (inputs_dir / WHEAT).write_text("- fortifiability\n")
    message = load_error(inputs_dir)
    assert f"{WHEAT} must be a mapping of data needs" in message
    assert "missing data need" not in message
