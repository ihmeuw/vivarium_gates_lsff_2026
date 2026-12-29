"""Tests of the `lsff` commands."""

import subprocess
from unittest import mock

import pytest
from click.testing import CliRunner

from lsff_utils import cli, data_prep, paths
from lsff_utils.data_prep.arms import Arm
from lsff_utils.data_prep.compute.strategies import StrategyRegistry
from lsff_utils.data_prep.inputs import InputError, input_data_need, load_all_inputs
from tests.conftest import INDIA_RICE, NIGERIA_WHEAT, TEST_KINDS, edit, use_sample_strategies


@pytest.fixture
def sample_inputs(inputs_dir):
    """The sample inputs, as the inputs that the commands read, with two active arms and one
    inactive arm that has no inputs file."""
    inactive_arm = Arm("nigeria", "salt", ("iron",), ("intervention",), "none")
    arms = [NIGERIA_WHEAT, INDIA_RICE, inactive_arm]
    with (
        mock.patch.object(data_prep.arms, "get_configured_arms", return_value=arms),
        mock.patch.object(input_data_need, "DATA_NEED_KINDS", TEST_KINDS),
        mock.patch.object(paths, "DATA_PREP_INPUTS_ROOT", inputs_dir),
        mock.patch.object(paths, "DATA_PREP_EXTRACTS_ROOT", inputs_dir.parent / "extracts"),
        use_sample_strategies(),
    ):
        yield inputs_dir


@pytest.fixture
def snakemake():
    """A mock of the Snakemake process, which exits with 0."""
    pytest.importorskip("snakemake")
    result = subprocess.CompletedProcess([], 0)
    with mock.patch.object(cli.subprocess, "run", return_value=result) as run:
        yield run


def _invoke(*args):
    """The result of an `lsff` command."""
    return CliRunner().invoke(cli.lsff, args)


def _break_two_files(inputs_dir):
    """Give one data need of each arm file an unknown compute strategy."""
    for file in (NIGERIA_WHEAT.file, INDIA_RICE.file):
        edit(inputs_dir / file, "compute_strategy: identity", "compute_strategy: unknown")


def _get_targets(snakemake):
    """The targets of each run of the mock Snakemake process."""
    commands = [call.args[0] for call in snakemake.call_args_list]
    return [command[command.index("--") + 1 :] for command in commands]


def _parse_built_args(options):
    """The arguments that `run` builds from the options, as Snakemake's own parser reads them."""
    snakemake_cli = pytest.importorskip("snakemake.cli")
    parsed = cli._parse_snakemake_options(options)
    args = cli._build_snakemake_args(options, parsed, ["etl"])
    return snakemake_cli.get_argument_parser().parse_args(args)


def test_validate_accepts_valid_inputs(sample_inputs):
    result = _invoke("validate")
    assert result.exit_code == 0, result.output
    # The files of the two active arms, two location files and the global file
    assert "valid (5 files)" in result.output


def test_validate_prints_the_problems_of_every_file(sample_inputs):
    """Each problem has its file and line, and the exit code is 1."""
    _break_two_files(sample_inputs)
    result = _invoke("validate")
    assert result.exit_code == 1
    assert "nigeria/wheat.yaml:" in result.output
    assert "india/rice.yaml:" in result.output


def test_validate_prints_a_problem_in_the_arm_list(sample_inputs):
    """A problem in the arm list is printed as a message, without a traceback."""
    data_prep.arms.get_configured_arms.side_effect = ValueError("unknown vehicle")
    result = _invoke("validate")
    assert result.exit_code == 1
    assert "Error: The arm list in 0050_config is not valid: unknown vehicle" in result.output


def test_load_all_inputs_reports_a_shared_problem_once(sample_inputs):
    """The data needs and the microdata settings are both read from a location file, and its
    invalid YAML is one problem."""
    (sample_inputs / "nigeria/location.yaml").write_text("a: [1\n")
    with pytest.raises(InputError) as error:
        load_all_inputs(sample_inputs, sample_inputs.parent / "extracts")
    assert [problem.path for problem in error.value.problems] == ["nigeria/location.yaml"]


def test_load_all_inputs_checks_the_microdata_settings(sample_inputs):
    path = sample_inputs / "nigeria/location.yaml"
    path.write_text(path.read_text() + "\nmicrodata:\n  unknown_survey: {}\n")
    with pytest.raises(InputError, match="unknown_survey"):
        load_all_inputs(sample_inputs, sample_inputs.parent / "extracts")


def test_run_takes_only_the_extracts_with_invalid_inputs(sample_inputs, snakemake):
    """With a problem in the inputs, `run` takes the extracts and does not run data prep."""
    _break_two_files(sample_inputs)
    result = _invoke("run")
    assert result.exit_code == 1
    assert "nigeria/wheat.yaml:" in result.output
    assert _get_targets(snakemake) == [["extracts"]]


def test_run_validates_against_the_new_extracts(sample_inputs, snakemake):
    """`run` accepts inputs that need an extract which the same run takes."""
    extract = sample_inputs.parent / "extracts/nigeria/dhs.csv"
    contents = extract.read_bytes()
    extract.unlink()
    assert _invoke("validate").exit_code == 1

    def take_extract(*args, **kwargs):
        """Write the extract, as the first Snakemake run does."""
        extract.write_bytes(contents)
        return subprocess.CompletedProcess([], 0)

    snakemake.side_effect = take_extract
    result = _invoke("run")
    assert result.exit_code == 0, result.output
    assert _get_targets(snakemake) == [["extracts"], ["etl", "check_data_prep_results"]]


def test_dry_run_warns_about_invalid_inputs(sample_inputs, snakemake):
    """A dry run takes no extracts, so it prints the problems and still shows the plan."""
    _break_two_files(sample_inputs)
    result = _invoke("run", "-n")
    assert result.exit_code == 0, result.output
    assert "nigeria/wheat.yaml:" in result.output
    assert "Warning: 2 problem(s) in the YAML inputs" in result.output
    assert _get_targets(snakemake) == [["extracts"], ["etl", "check_data_prep_results"]]


def test_run_checks_the_microdata_settings_first(sample_inputs, snakemake):
    """A problem in the settings that the Snakefile reads stops `run` before Snakemake."""
    (sample_inputs / "nigeria/location.yaml").write_text("a: [1\n")
    result = _invoke("run")
    assert result.exit_code == 1
    assert "nigeria/location.yaml:" in result.output
    snakemake.assert_not_called()


def test_run_starts_snakemake_in_the_repository(sample_inputs, snakemake):
    """Both Snakemake runs get the user's options, and start in the repository root."""
    result = _invoke("run", "-n", "--quiet", "rules")
    assert result.exit_code == 0, result.output
    options = [
        *["-m", "snakemake", "-c1", "-n", "--quiet", "rules"],
        *["--config", "write_local=true", "--"],
    ]
    assert [call.args[0][1:] for call in snakemake.call_args_list] == [
        [*options, "extracts"],
        [*options, "etl", "check_data_prep_results"],
    ]
    for call in snakemake.call_args_list:
        assert call.kwargs["cwd"] == paths.REPO_ROOT


@pytest.mark.parametrize("exit_codes", [[3], [0, 3]])
def test_run_stops_when_snakemake_fails(sample_inputs, snakemake, exit_codes):
    """`run` stops at the Snakemake run that fails, and exits with its exit code."""
    snakemake.side_effect = [subprocess.CompletedProcess([], code) for code in exit_codes]
    assert _invoke("run").exit_code == 3
    assert snakemake.call_count == len(exit_codes)


@pytest.mark.parametrize(
    "options",
    [
        ["--config", "write_local=false"],
        ["-C", "a=1", "write_local=true"],
        ["--config=write_local=false"],
        ["-Cwrite_local=false"],
    ],
)
def test_run_refuses_write_local(sample_inputs, snakemake, options):
    result = _invoke("run", *options)
    assert result.exit_code == 2
    assert "write_local cannot be set" in result.output
    snakemake.assert_not_called()


def test_run_leaves_the_cores_to_jobs():
    """Snakemake takes the number of cores from `--jobs` only if `--cores` is not given."""
    args = _parse_built_args(["-j8"])
    assert args.cores is None
    assert str(args.jobs) == "8"


@pytest.mark.parametrize(
    "options, cores, config",
    [
        ([], "1", {"write_local=true"}),
        (["-c4"], "4", {"write_local=true"}),
        (["--config", "a=1", "b=2"], "1", {"write_local=true", "a=1", "b=2"}),
        (["-C", "a=1", "-n"], "1", {"write_local=true", "a=1"}),
        (["--config=a=1"], "1", {"write_local=true", "a=1"}),
        (["-Ca=1"], "1", {"write_local=true", "a=1"}),
        # Snakemake uses only the last --config
        (["--config", "a=1", "--config", "b=2"], "1", {"write_local=true", "b=2"}),
    ],
)
def test_snakemake_reads_the_options_as_intended(options, cores, config):
    """Snakemake's own parser gets the user's options, the defaults that they do not
    replace, and the targets."""
    args = _parse_built_args(options)
    assert str(args.cores) == cores
    assert set(args.config) == config
    assert args.targets == ["etl"]


def test_strategies_lists_every_strategy():
    """Each strategy is listed with its docstring, and each parameter with its unit."""
    result = _invoke("strategies")
    assert result.exit_code == 0, result.output
    registry = StrategyRegistry()
    for name in registry.get_strategy_names():
        strategy = registry.get_strategy(name)
        assert name in result.output.splitlines()
        for line in strategy.docstring.splitlines():
            assert line in result.output
        for parameter, unit in strategy.units.items():
            assert f"{parameter} ({unit})" in result.output
    # `identity` has no units
    assert "any, each in its own unit" in result.output
