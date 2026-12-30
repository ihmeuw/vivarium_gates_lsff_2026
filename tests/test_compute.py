"""Tests of computing and writing the data needs of an inputs file."""

import os
import re
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pandas as pd
import pytest
import yaml

from lsff_utils import config_utils
from lsff_utils.data_prep import arms, compute, outputs
from lsff_utils.data_prep.arms import Arm
from lsff_utils.data_prep.compute.strategies import ComputeStrategyError, StrategyRegistry
from lsff_utils.data_prep.data_need import DataNeed
from lsff_utils.data_prep.inputs import (
    DataNeedGroupKind,
    DataNeedKind,
    InputDataNeed,
    input_data_need,
)
from lsff_utils.data_prep.layout import Scope
from tests.conftest import make_parameters

REPOSITORY = Path(__file__).resolve().parents[1]
ARM_FILE = "nigeria/wheat.yaml"
ARM = Arm("nigeria", "wheat", ("iron",), ("intervention",))
INACTIVE_ARM = Arm("nigeria", "rice", ("iron",), ("intervention",), run_through="none")
FORTIFIABILITY = DataNeedKind(short_name="fortifiability", unit="proportion")
KINDS = [
    DataNeedKind(
        short_name="share",
        group_kind=DataNeedGroupKind(name="consumption"),
        unit="proportion",
    ),
    FORTIFIABILITY,
    DataNeedKind(short_name="{fortificant}_baseline_any_coverage", unit="proportion"),
    DataNeedKind(short_name="{fortificant}_baseline_effectiveness", unit="proportion"),
    DataNeedKind(
        short_name="{fortificant}_intervention_coverage",
        unit="proportion",
        varies_by_scenario=True,
    ),
    DataNeedKind(
        short_name="{fortificant}_intervention_effectiveness",
        unit="proportion",
        varies_by_scenario=True,
    ),
    DataNeedKind(short_name="{vehicle}_hb_effect", _scope=Scope.GLOBAL, unit="g/L"),
]
QUINTILES = ["1", "2", "3", "4", "5"]


def make_need(value, units="proportion"):
    """The YAML contents of a data need that is one number."""
    return {
        "reason": "A test value",
        "decider": "research team",
        "date_of_decision": "2026-10-01",
        "compute_strategy": "identity",
        "parameters": {"value": "survey"},
        "sources": {"survey": {"citation": "Test survey", "value": value, "units": units}},
    }


def write_arm_file(inputs_dir, intervention_coverage=0.8):
    """Write the inputs file of the arm, whose consumption share is in a CSV."""
    contents = {
        "consumption": {
            "reason": "A test value",
            "decider": "research team",
            "date_of_decision": "2026-10-01",
            "sources": {
                "survey": {
                    "citation": "Test survey",
                    "file": "share.csv",
                    "units": "proportion",
                }
            },
            "data_needs": {
                "share": {
                    "compute_strategy": "identity",
                    "parameters": {"value": "survey"},
                }
            },
        },
        "fortifiability": make_need(0.9),
        "iron_baseline_any_coverage": make_need(0.4),
        "iron_baseline_effectiveness": make_need(0.5),
        "iron_intervention_coverage": make_need(intervention_coverage),
        "iron_intervention_effectiveness": make_need(0.7),
    }
    (inputs_dir / ARM_FILE).write_text(yaml.safe_dump(contents, sort_keys=False))


@pytest.fixture
def small_inputs_dir(tmp_path, monkeypatch):
    """The inputs of one small arm, which is the only active arm during the test."""
    monkeypatch.setattr(arms, "get_configured_arms", lambda: [ARM, INACTIVE_ARM])
    monkeypatch.setattr(input_data_need, "DATA_NEED_KINDS", KINDS)
    inputs_dir = tmp_path / "inputs"
    (inputs_dir / "data").mkdir(parents=True)
    (inputs_dir / "nigeria").mkdir()
    (tmp_path / "extracts").mkdir()
    (inputs_dir / "data" / "share.csv").write_text(
        "wealth_quintile,value\n1,0.5\n2,0.6\n3,0.7\n4,0.8\n5,0.9\n"
    )
    global_contents = {"wheat_hb_effect": make_need(2.08, units="g/L")}
    (inputs_dir / "global.yaml").write_text(yaml.safe_dump(global_contents))
    write_arm_file(inputs_dir)
    return inputs_dir


def compute_file(inputs_dir, inputs_file=ARM_FILE, output_files=None):
    """Compute an inputs file, and return the table of each CSV written, by its path.

    The extracts and the outputs are next to the inputs directory. `output_files` are the
    files to write, relative to the outputs directory. If it is None, they are the ones that
    the configured arms require.
    """
    outputs_dir = inputs_dir.parent / "results"
    if output_files is None:
        required = outputs.get_required_output_files(arms.get_configured_arms())
        output_files = required[inputs_file]
    compute.compute_data_needs(
        inputs_dir,
        inputs_file,
        inputs_dir.parent / "extracts",
        outputs_dir,
        # Snakemake gives the paths as strings
        [str(outputs_dir / output_file) for output_file in output_files],
    )
    return {
        path: pd.read_csv(outputs_dir / path, dtype={"wealth_quintile": str})
        for path in list_files(outputs_dir)
    }


def make_data_need(compute_strategy="identity", **tables):
    """A resolved data need, with a parameter in `proportion` for each table."""
    need = InputDataNeed(
        name="fortifiability",
        kind=FORTIFIABILITY,
        compute_strategy=StrategyRegistry().get_strategy(compute_strategy),
        parameter_references={},
        path=ARM_FILE,
        line=1,
        reason="A test value",
        decider="research team",
        date_of_decision="2026-10-01",
        sources={},
    )
    need.parameters = make_parameters(tables, {name: "proportion" for name in tables})
    return need


def make_number(value):
    """The table of one number."""
    return pd.DataFrame({"value": [value]})


def make_quintile_table(values):
    """The table of one value for each wealth quintile."""
    return pd.DataFrame({"wealth_quintile": QUINTILES, "value": values})


def list_files(directory):
    """The path of every file in a directory, relative to it. Empty if it does not exist."""
    return {
        path.relative_to(directory).as_posix()
        for path in directory.rglob("*")
        if path.is_file()
    }


def test_data_need_table_has_its_dimensions_and_value():
    """A computed table has the parameters' dimensions and `value`, with no `value_name`, sorted by the dimensions."""
    # The columns and the rows are not in the order of the outputs
    table = pd.DataFrame(
        {
            "wealth_quintile": ["2", "1", "2", "1"],
            "sex": ["male", "male", "female", "female"],
            "value": [0.4, 0.3, 0.2, 0.1],
        }
    )
    need = make_data_need(value=table)
    need.compute()
    expected = pd.DataFrame(
        {
            "sex": ["female", "female", "male", "male"],
            "wealth_quintile": ["1", "2", "1", "2"],
            "value": [0.1, 0.2, 0.3, 0.4],
        }
    )
    pd.testing.assert_frame_equal(need.table, expected)


def test_data_need_with_no_dimensions_is_one_row():
    """A single number gives a table with one row and the column `value`."""
    need = make_data_need(value=make_number(0.9))
    need.compute()
    pd.testing.assert_frame_equal(need.table, make_number(0.9))


def test_strategy_that_gives_several_values_raises():
    """The error names the data need and its inputs file."""
    # Identity gives a value for each of its parameters
    need = make_data_need(value=make_number(0.9), other=make_number(0.1))
    with pytest.raises(ComputeStrategyError) as error:
        need.compute()
    assert "fortifiability" in str(error.value)
    assert ARM_FILE in str(error.value)


def test_strategy_that_gives_one_value_with_another_name_raises():
    """One value that is not named `value` raises ComputeStrategyError."""
    need = make_data_need(coverage=make_number(0.9))
    with pytest.raises(ComputeStrategyError) as error:
        need.compute()
    assert "fortifiability" in str(error.value)
    assert ARM_FILE in str(error.value)


def test_outputs_of_an_arm_file(small_inputs_dir):
    """From YAML that uses only identity, the arm's outputs are the expected tables, with effective coverage, keyed by path."""
    tables = compute_file(small_inputs_dir)
    partial_paths = {
        "partial_coverage_amount/mean/nigeria/wheat.csv",
        "partial_coverage_amount/sd/nigeria/wheat.csv",
    }
    expected_tables = {
        "consumption/share": make_quintile_table([0.5, 0.6, 0.7, 0.8, 0.9]),
        "fortifiability": make_number(0.9),
        "iron_baseline_any_coverage": make_number(0.4),
        "iron_baseline_full_coverage": make_number(0.4),
        "iron_baseline_effectiveness": make_number(0.5),
        "iron_intervention_coverage": make_number(0.8),
        "iron_intervention_effectiveness": make_number(0.7),
        # Share x 0.4 x 0.5
        "iron_baseline_effective_coverage": make_quintile_table(
            [0.10, 0.12, 0.14, 0.16, 0.18]
        ),
        # Share x 0.8 x 0.9 x 0.7
        "iron_intervention_effective_coverage": make_quintile_table(
            [0.252, 0.3024, 0.3528, 0.4032, 0.4536]
        ),
    }
    expected_paths = {f"{name}/nigeria/wheat.csv" for name in expected_tables}
    assert set(tables) == expected_paths | partial_paths
    for name, expected in expected_tables.items():
        table = tables[f"{name}/nigeria/wheat.csv"]
        pd.testing.assert_frame_equal(table, expected)
    for path in partial_paths:
        assert len(tables[path]) > 0
        assert (tables[path]["value"] == 0).all()


def test_outputs_of_the_global_file(small_inputs_dir):
    """`global.yaml` gives its data needs once, with no coverage data needs."""
    tables = compute_file(small_inputs_dir, "global.yaml")
    assert set(tables) == {"wheat_hb_effect.csv"}
    pd.testing.assert_frame_equal(tables["wheat_hb_effect.csv"], make_number(2.08))


def test_strategy_that_fails_raises_with_the_data_need_and_its_file():
    """A strategy that divides by a share of 0 raises an error that names the data need and its inputs file."""
    need = make_data_need(
        compute_strategy="assumed_cv_consumer_sd",
        share=make_number(0.0),
        mean=make_number(1.0),
        cv=make_number(1.0),
    )
    need.parameters = make_parameters(
        {name: parameter.table for name, parameter in need.parameters.items()},
        {"share": "proportion", "mean": "g/day", "cv": "ratio"},
    )
    with pytest.raises(ComputeStrategyError) as error:
        need.compute()
    assert "fortifiability" in str(error.value)
    assert ARM_FILE in str(error.value)


def test_coverage_error_names_the_inputs_file(small_inputs_dir):
    """A target below the current coverage raises an error that names the arm's file."""
    # The target is 0.1 x 0.9 and the current coverage is 0.4
    write_arm_file(small_inputs_dir, intervention_coverage=0.1)
    with pytest.raises(ValueError, match=re.escape(ARM_FILE)) as error:
        compute_file(small_inputs_dir)
    assert "iron_intervention_effective_coverage" in str(error.value)


def test_data_need_writes_its_table_to_its_own_path(tmp_path):
    """`to_csv` makes the directories, and the CSV reads back as the table."""
    table = make_quintile_table([0.5, 0.6, 0.7, 0.8, 0.9])
    DataNeed("consumption.share", ARM_FILE, table).to_csv(tmp_path / "results")
    assert list_files(tmp_path / "results") == {"consumption/share/nigeria/wheat.csv"}
    path = tmp_path / "results/consumption/share/nigeria/wheat.csv"
    written = pd.read_csv(path, dtype={"wealth_quintile": str})
    pd.testing.assert_frame_equal(written, table)


def test_data_need_that_is_not_computed_has_no_table(tmp_path):
    """Reading or writing the table before `compute` raises an error that names the data need."""
    need = make_data_need(value=make_number(0.9))
    with pytest.raises(RuntimeError, match="'fortifiability' in nigeria/wheat.yaml is not"):
        need.table
    with pytest.raises(RuntimeError, match="not computed yet"):
        need.to_csv(tmp_path / "results")
    assert list_files(tmp_path / "results") == set()


def test_nothing_is_written_if_an_output_fails(small_inputs_dir, tmp_path):
    """If the coverage data needs cannot be calculated, no file is written."""
    write_arm_file(small_inputs_dir, intervention_coverage=0.1)
    with pytest.raises(ValueError):
        compute_file(small_inputs_dir)
    assert list_files(tmp_path / "results") == set()


def test_output_file_that_no_data_need_gives_raises(small_inputs_dir, tmp_path):
    """The error names the inputs file and each output file that was not computed, and no file
    is written."""
    output_files = [
        "fortifiability/nigeria/wheat.csv",
        "consumption/mean/nigeria/wheat.csv",
        "consumption/sd/nigeria/wheat.csv",
    ]
    with pytest.raises(ValueError, match=re.escape(ARM_FILE)) as error:
        compute_file(small_inputs_dir, output_files=output_files)
    assert "fortifiability" not in str(error.value)
    assert output_files[1] in str(error.value)
    assert output_files[2] in str(error.value)
    assert list_files(tmp_path / "results") == set()


def test_data_need_of_an_inactive_arm_is_not_written(small_inputs_dir):
    """`global.yaml` can keep the data need of a vehicle that only an inactive arm uses. Its
    CSV is not written."""
    contents = {
        "wheat_hb_effect": make_need(2.08, units="g/L"),
        "rice_hb_effect": make_need(1.5, units="g/L"),
    }
    (small_inputs_dir / "global.yaml").write_text(yaml.safe_dump(contents))
    assert set(compute_file(small_inputs_dir, "global.yaml")) == {"wheat_hb_effect.csv"}


def _dry_run(force_option, targets):
    """The result of a Snakemake dry run for some output files."""
    options = ["-n", force_option, "-c1", "--config", "write_local=true", "env_setup=true"]
    # Use the source of this checkout, and not an installed copy of another one
    python_path = os.pathsep.join(
        path for path in (str(REPOSITORY / "src"), os.environ.get("PYTHONPATH")) if path
    )
    return subprocess.run(
        [sys.executable, "-m", "snakemake", *options, "--", *targets],
        cwd=REPOSITORY,
        env={**os.environ, "PYTHONPATH": python_path},
        capture_output=True,
        text=True,
    )


def test_snakemake_runs_only_the_rule_of_the_arm():
    """A Snakemake dry run for one output of Nigeria wheat plans `compute_nigeria_wheat` and no other compute rule. Skipped if Snakemake is not installed."""
    pytest.importorskip("snakemake")
    output_file = str(REPOSITORY / "0100_data_prep/results/fortifiability/nigeria/wheat.csv")
    # Forced, because Snakemake plans nothing for an output that is up to date
    result = _dry_run("-f", targets=[output_file])
    printed = result.stdout + result.stderr
    assert result.returncode == 0, printed
    rules = set(re.findall(r"\bcompute_\w+", printed))
    assert rules == {"compute_nigeria_wheat"}


def test_every_model_rule_is_planned_for_every_arm():
    """A forced Snakemake dry run for the results of every active arm plans each model rule
    once for each arm that needs it. If a Snakefile has a typo in the name of a data need, no
    rule writes the input. Snakemake then uses the committed output, if there is one, and
    leaves out the job without an error. Skipped if Snakemake is not installed."""
    pytest.importorskip("snakemake")
    with mock.patch.object(config_utils, "CONFIG_DIR", REPOSITORY / "0050_config"):
        active_arms = [arm for arm in arms.get_configured_arms() if arm.is_active()]
    iron_arms = [arm for arm in active_arms if "iron" in arm.fortificants]
    folate_arms = [arm for arm in active_arms if "folate" in arm.fortificants]
    ethiopia_arms = [arm for arm in active_arms if arm.location == "ethiopia"]
    targets = [
        f"5000_analyze_results/results/{arm.location}/{arm.vehicle}/{table}"
        for arm in active_arms
        for table in ("dalys_by_scenario.csv", "ntd_cases_by_scenario.csv")
    ]
    result = _dry_run("--forceall", targets=targets)
    printed = result.stdout + result.stderr
    assert result.returncode == 0, printed
    counts = {
        rule: int(count)
        for rule, count in re.findall(r"^(\w+) +(\d+)$", printed, re.MULTILINE)
    }
    expected = {
        "pregnancy_artifacts": len(iron_arms),
        "child_artifacts": len(iron_arms),
        "non_pregnant_anemia": len(iron_arms),
        "non_pregnant_anemia_ethiopia_folate": len(ethiopia_arms),
        "neural_tube_defects_model": len(folate_arms),
        "cases_by_scenario": len(active_arms),
    }
    assert all(expected.values())
    assert {rule: counts.get(rule) for rule in expected} == expected
