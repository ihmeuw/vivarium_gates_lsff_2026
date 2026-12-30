"""Tests that data prep changes its results only when every inputs file is computed.

They run the ETL rules of `0100_data_prep/Snakefile` with Snakemake in a copy of the
repository. The tests are skipped if Snakemake is not installed.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("snakemake")

REPO_ROOT = Path(__file__).resolve().parents[1]

# A compute strategy that loads without a problem and fails when it computes
FAILING_STRATEGY = '''

@compute_strategy(units={"value": "proportion"})
def fails(value: float) -> float:
    """Fail."""
    raise ValueError("this strategy fails")
'''


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """A copy of the repository in which `etl` ran once."""
    repository = _copy_repository(tmp_path_factory.mktemp("built"))
    # The committed results are up to date, so the first run is forced
    returncode, printed = _run(repository, "-F", "etl")
    assert returncode == 0, printed
    return repository


@pytest.fixture
def repository(built):
    """The built copy. After the test its inputs are restored and `etl` runs again."""
    yield built
    shutil.copytree(
        REPO_ROOT / "0100_data_prep/inputs",
        built / "0100_data_prep/inputs",
        dirs_exist_ok=True,
        copy_function=shutil.copyfile,
    )
    returncode, printed = _run(built, "etl")
    assert returncode == 0, printed


def test_first_run_gives_the_committed_results(built):
    """The run gives the same results as the committed ones."""
    results = {path: content for path, (content, _) in _read_results(built).items()}
    committed = {path: content for path, (content, _) in _read_results(REPO_ROOT).items()}
    assert results == committed


@pytest.mark.parametrize("failure", ["validation", "compute"])
def test_failed_file_changes_no_result(repository, failure):
    """If one inputs file fails, no result is changed, deleted or written again, and the next
    run without the problem publishes the edits of both files."""
    before = _read_results(repository)
    _set_fortifiability(repository, "rice", 0.5)
    if failure == "validation":
        _set_fortifiability(repository, "wheat", 0.95, extra="  bad_key: 1\n")
    else:
        _set_fortifiability(repository, "wheat", 0.95, strategy="fails")

    # `-k` makes sure that rice is computed, whichever file comes first
    returncode, printed = _run(repository, "-k", "etl")

    assert returncode != 0
    assert "Error in rule compute_nigeria_wheat" in printed
    assert _get_fortifiability(repository, "rice", folder="build/results") == 0.5
    assert _read_results(repository) == before

    _set_fortifiability(repository, "wheat", 0.95)
    returncode, printed = _run(repository, "etl")
    assert returncode == 0, printed
    assert _get_fortifiability(repository, "rice") == 0.5
    assert _get_fortifiability(repository, "wheat") == 0.95


def test_edit_to_one_arm_runs_only_that_arm(repository):
    """An edit to rice runs only the compute and publish rules of rice."""
    before = _read_results(repository)
    _set_fortifiability(repository, "rice", 0.6)

    returncode, printed = _run(repository, "etl")

    assert returncode == 0, printed
    assert _get_rules(printed) == {"compute_nigeria_rice", "publish_nigeria_rice"}
    after = _read_results(repository)
    assert _get_fortifiability(repository, "rice") == 0.6
    rewritten = {path for path in after if after[path] != before[path]}
    assert rewritten == {path for path in after if path.endswith("nigeria/rice.csv")}


def test_no_edit_runs_nothing(repository):
    """`etl` runs no rule if no input changed."""
    returncode, printed = _run(repository, "etl")
    assert returncode == 0, printed
    assert _get_rules(printed) == set()


def test_unpublished_results_are_published_with_a_later_edit(repository):
    """`compute_nigeria_rice` changes no result. After an edit to wheat, `etl` publishes both."""
    before = _read_results(repository)
    _set_fortifiability(repository, "rice", 0.7)
    returncode, printed = _run(repository, "compute_nigeria_rice")
    assert returncode == 0, printed
    assert _read_results(repository) == before

    _set_fortifiability(repository, "wheat", 0.9)
    returncode, printed = _run(repository, "etl")

    assert returncode == 0, printed
    assert _get_fortifiability(repository, "rice") == 0.7
    assert _get_fortifiability(repository, "wheat") == 0.9


def test_skip_data_prep_uses_the_committed_results(tmp_path):
    """With no staged CSVs and an edited input, `skip_data_prep=true` runs no rule."""
    repository = _copy_repository(tmp_path)
    _set_fortifiability(repository, "rice", 0.5)

    returncode, printed = _run(repository, "etl", config=["skip_data_prep=true"])

    assert returncode == 0, printed
    assert _get_rules(printed) == set()


def test_skip_data_prep_builds_only_missing_results(tmp_path):
    """With `skip_data_prep=true`, a missing rice result runs only the rules of rice, and an
    outdated staged CSV is computed again."""
    repository = _copy_repository(tmp_path)
    _set_fortifiability(repository, "rice", 0.5)
    returncode, printed = _run(repository, "compute_nigeria_rice")
    assert returncode == 0, printed
    _set_fortifiability(repository, "rice", 0.6)
    (repository / "0100_data_prep/results/fortifiability/nigeria/rice.csv").unlink()

    returncode, printed = _run(repository, "etl", config=["skip_data_prep=true"])

    assert returncode == 0, printed
    assert _get_rules(printed) == {"compute_nigeria_rice", "publish_nigeria_rice"}
    assert _get_fortifiability(repository, "rice") == 0.6


def _copy_repository(target):
    """Copy what Snakemake needs to the target directory, and add the failing strategy."""
    ignore = shutil.ignore_patterns("build", "workbooks", "__pycache__", "*.egg-info")
    for directory in ("0050_config", "0100_data_prep", "src"):
        shutil.copytree(REPO_ROOT / directory, target / directory, ignore=ignore)
    for snakefile in [REPO_ROOT / "Snakefile", *REPO_ROOT.glob("*/Snakefile")]:
        copy = target / snakefile.relative_to(REPO_ROOT)
        copy.parent.mkdir(exist_ok=True)
        shutil.copy2(snakefile, copy)
    with (target / "src/lsff_utils/data_prep/compute/strategy_functions.py").open(
        "a"
    ) as file:
        file.write(FAILING_STRATEGY)
    return target


def _run(repository, *arguments, config=()):
    """The exit code and the output of a Snakemake run in the repository."""
    result = subprocess.run(
        [sys.executable, "-m", "snakemake", "-c4", *arguments]
        + ["--config", "write_local=true", "env_setup=true", *config],
        cwd=repository,
        env={**os.environ, "PYTHONPATH": str(repository / "src")},
        capture_output=True,
        text=True,
    )
    return result.returncode, result.stdout + result.stderr


def _get_rules(printed):
    """The compute and publish rules that a run started."""
    return set(re.findall(r"^(?:local)?rule ((?:compute|publish)_\w+):", printed, re.M))


def _read_results(repository):
    """The content and the modification time of each result, by path."""
    results = repository / "0100_data_prep/results"
    return {
        path.relative_to(results).as_posix(): (path.read_bytes(), path.stat().st_mtime_ns)
        for path in results.rglob("*.csv")
    }


def _get_fortifiability(repository, vehicle, folder="results"):
    """The fortifiability of a Nigeria arm in the results or in another folder of data prep."""
    path = repository / f"0100_data_prep/{folder}/fortifiability/nigeria/{vehicle}.csv"
    return float(path.read_text().splitlines()[1])


def _set_fortifiability(repository, vehicle, value, strategy="identity", extra=""):
    """Replace the fortifiability of a Nigeria arm with an assumed value."""
    path = repository / f"0100_data_prep/inputs/nigeria/{vehicle}.yaml"
    block = f"""fortifiability:
  reason: Test
  decider: unknown
  date_of_decision: unknown
  compute_strategy: {strategy}
  parameters:
    value: assumed
  sources:
    assumed:
      citation: Test
      value: {value}
      units: proportion
{extra}"""
    text, count = re.subn(
        r"^fortifiability:\n(?: .*\n|\n)*", block + "\n", path.read_text(), flags=re.M
    )
    assert count == 1
    path.write_text(text)
