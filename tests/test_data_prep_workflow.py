"""Tests of the ETL rules in `0100_data_prep/Snakefile`, by dry runs in a copy of its files.

A dry run is `snakemake -n -F -c1 -s <repo>/Snakefile -d <copy> --config write_local=true
env_setup=true -- etl`. It is forced with `-F`, because the outputs are the committed results
of this checkout and not files in the copy, and Snakemake plans no rule for an output that is
up to date. The copy needs `0050_config/`, `0100_data_prep/inputs/` and
`0100_data_prep/extracts/`. The output lists each planned rule with its inputs. The tests are
skipped if Snakemake is not installed.

The extraction rule of a survey and location is `extract_<survey>_<location>`, and its output
is the marker `0100_data_prep/build/<location>/<survey>_extracted`. The compute rules are
`compute_<location>_<vehicle>`, `compute_<location>_location` and `compute_global`.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import edit

pytest.importorskip("snakemake")

REPO_ROOT = Path(__file__).resolve().parents[1]
INPUTS = "0100_data_prep/inputs"
EXTRACTS = "0100_data_prep/extracts"
BUILD = "0100_data_prep/build"
NIGERIA_MARKER = f"{BUILD}/nigeria/dhs_extracted"
INDIA_MARKER = f"{BUILD}/india/dhs_extracted"


@pytest.fixture(scope="module")
def committed_plan(tmp_path_factory):
    """The plan of `etl` with the committed inputs and extracts."""
    directory = tmp_path_factory.mktemp("committed")
    _copy_data_prep(directory)
    return _plan_etl(directory)


def test_committed_settings_plan_no_extraction(committed_plan):
    """With the committed inputs and extracts, `etl` plans the compute rules and no
    extraction rule."""
    assert _get_compute_rules(committed_plan)
    assert _get_extraction_rules(committed_plan) == set()


def test_changed_setting_plans_only_its_survey_and_location(tmp_path):
    """A new Nigeria DHS round plans `extract_dhs_nigeria` and no other extraction rule. Every
    Nigeria compute rule has its marker as an input, and no other compute rule has it."""
    _copy_data_prep(tmp_path)
    edit(tmp_path / INPUTS / "nigeria/location.yaml", "round: 2023-2024", "round: 2030")

    plan = _plan_etl(tmp_path)

    assert _get_extraction_rules(plan) == {"extract_dhs_nigeria"}
    compute_rules = _get_compute_rules(plan)
    assert {"nigeria", "india"} <= {_get_location(name) for name in compute_rules}
    for name, inputs in compute_rules.items():
        expected = {NIGERIA_MARKER} if _get_location(name) == "nigeria" else set()
        assert _get_markers(inputs) == expected, name


def test_changed_settings_of_one_survey_plan_a_rule_per_location(tmp_path):
    """New DHS rounds in Nigeria and India plan `extract_dhs_nigeria` and
    `extract_dhs_india`. The compute rules of each location have only its own marker."""
    _copy_data_prep(tmp_path)
    edit(tmp_path / INPUTS / "nigeria/location.yaml", "round: 2023-2024", "round: 2030")
    edit(tmp_path / INPUTS / "india/location.yaml", "round: 2015-2016", "round: 2030")

    plan = _plan_etl(tmp_path)

    assert _get_extraction_rules(plan) == {"extract_dhs_nigeria", "extract_dhs_india"}
    compute_rules = _get_compute_rules(plan)
    assert {"nigeria", "india"} <= {_get_location(name) for name in compute_rules}
    markers = {"nigeria": {NIGERIA_MARKER}, "india": {INDIA_MARKER}}
    for name, inputs in compute_rules.items():
        assert _get_markers(inputs) == markers.get(_get_location(name), set()), name


def test_compute_rules_read_only_the_extracts_of_their_location(committed_plan):
    """The microdata extracts among the inputs of a compute rule are all of the extracts of
    its own location, and `compute_global` has none. Every compute rule has
    `gates_foundation.csv` as an input."""
    compute_rules = _get_compute_rules(committed_plan)
    assert "compute_global" in compute_rules
    for name, inputs in compute_rules.items():
        # `compute_global` has no directory of extracts, so it gets no files here
        microdata_extracts = (REPO_ROOT / EXTRACTS / _get_location(name)).glob("*.csv")
        expected = {str(path.relative_to(REPO_ROOT)) for path in microdata_extracts}
        expected.add(f"{EXTRACTS}/gates_foundation.csv")
        actual = {path for path in inputs if path.startswith(f"{EXTRACTS}/")}
        assert actual == expected, name


def test_extracts_plans_no_compute_rule(tmp_path):
    """After a new Nigeria DHS round, `extracts` plans `extract_dhs_nigeria` and no compute
    rule."""
    _copy_data_prep(tmp_path)
    edit(tmp_path / INPUTS / "nigeria/location.yaml", "round: 2023-2024", "round: 2030")

    plan = _plan_etl(tmp_path, target="extracts")

    assert _get_extraction_rules(plan) == {"extract_dhs_nigeria"}
    assert _get_compute_rules(plan) == {}


def _copy_data_prep(target):
    """Copy the files that a dry run needs to the target directory."""
    for directory in ("0050_config", INPUTS, EXTRACTS):
        shutil.copytree(REPO_ROOT / directory, target / directory)


def _plan_etl(directory, target="etl"):
    """The inputs of each rule that a dry run of a target in a directory plans, by rule name."""
    options = ["-n", "-F", "-c1", "-s", str(REPO_ROOT / "Snakefile"), "-d", str(directory)]
    config = ["--config", "write_local=true", "env_setup=true"]
    # Use the source of this checkout, and not an installed copy of another one
    python_path = os.pathsep.join(
        path for path in (str(REPO_ROOT / "src"), os.environ.get("PYTHONPATH")) if path
    )
    result = subprocess.run(
        [sys.executable, "-m", "snakemake", *options, *config, "--", target],
        cwd=directory,
        env={**os.environ, "PYTHONPATH": python_path},
        capture_output=True,
        text=True,
    )
    printed = result.stdout + result.stderr
    assert result.returncode == 0, f"The dry run failed:\n{printed}"
    return _parse_plan(printed)


def _parse_plan(printed):
    """The inputs of each planned rule in the output of a dry run, by rule name."""
    plan = {}
    name = None
    for line in printed.splitlines():
        rule = re.fullmatch(r"(?:local)?rule (\w+):", line)
        if rule:
            name = rule[1]
            plan[name] = set()
        elif name and line.startswith("    input: "):
            plan[name] = set(line.removeprefix("    input: ").split(", "))
    return plan


def _get_compute_rules(plan):
    """The inputs of each planned compute rule, by rule name."""
    return {name: inputs for name, inputs in plan.items() if name.startswith("compute_")}


def _get_extraction_rules(plan):
    """The names of the planned extraction rules."""
    return {name for name in plan if name.startswith("extract_")}


def _get_location(compute_rule):
    """The location of a compute rule, or `global`."""
    return compute_rule.split("_")[1]


def _get_markers(inputs):
    """The extraction markers among the inputs of a rule."""
    return {path for path in inputs if path.startswith(f"{BUILD}/")}
