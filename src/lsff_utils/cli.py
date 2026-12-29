"""The `lsff` commands, which check and run data prep."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import TYPE_CHECKING

import click

from lsff_utils import paths
from lsff_utils.data_prep import arms
from lsff_utils.data_prep.compute.strategies import StrategyRegistry
from lsff_utils.data_prep.inputs import InputError, load_all_inputs

if TYPE_CHECKING:
    from collections.abc import Sequence

    from lsff_utils.data_prep.compute.strategies import Strategy

_RUN_TARGETS = ("etl", "check_data_prep_results")


@click.group()
def lsff() -> None:
    """Check and run data prep."""


@lsff.command()
def validate() -> None:
    """Check the YAML inputs of every arm that runs."""
    _validate_inputs()


@lsff.command(context_settings={"ignore_unknown_options": True})
@click.argument("snakemake_options", nargs=-1, type=click.UNPROCESSED)
def run(snakemake_options: tuple[str, ...]) -> None:
    """Check the YAML inputs, then run data prep and check its results.

    SNAKEMAKE_OPTIONS go to Snakemake, such as -n for a dry run. The default is -c1. Put
    --config last.
    """
    command = [sys.executable, "-m", "snakemake", *_build_snakemake_args(snakemake_options)]
    _validate_inputs()
    sys.exit(subprocess.run(command, cwd=paths.REPO_ROOT).returncode)


@lsff.command()
def strategies() -> None:
    """List the compute strategies, with their parameters and units."""
    registry = StrategyRegistry()
    names = registry.get_strategy_names()
    click.echo("\n\n".join(_describe_strategy(registry.get_strategy(name)) for name in names))


def _validate_inputs() -> None:
    """Load every inputs file. Print the problems and exit with 1 if there are any."""
    try:
        arms.get_configured_arms()
    except ValueError as error:
        raise click.ClickException(f"The arm list in 0050_config is not valid: {error}")
    try:
        needs_by_file = load_all_inputs(
            paths.DATA_PREP_INPUTS_ROOT, paths.DATA_PREP_EXTRACTS_ROOT
        )
    except InputError as error:
        # A path from the current directory is a link in the VS Code terminal
        inputs_dir = os.path.relpath(paths.DATA_PREP_INPUTS_ROOT)
        for problem in error.problems:
            click.echo(f"{inputs_dir}/{problem}", err=True)
        raise click.ClickException(f"{len(error.problems)} problem(s) in the YAML inputs")
    click.echo(f"The YAML inputs are valid ({len(needs_by_file)} files).")


def _build_snakemake_args(options: Sequence[str]) -> list[str]:
    """Return the Snakemake arguments: the user's options, the defaults and the targets.

    Data prep writes only to the repository, but without `write_local=true` the root Snakefile
    needs the team drive. Raise UsageError if the options give `write_local`.
    """
    # Not every install has Snakemake, and the other commands do not need it
    from snakemake.cli import get_argument_parser

    parsed = get_argument_parser().parse_args(list(options))
    settings = parsed.config or []
    if any(setting.startswith("write_local=") for setting in settings):
        raise click.UsageError(
            "write_local cannot be set, because data prep writes only to the repository"
        )
    # --jobs also sets the number of cores, unless --cores is given
    cores = ["-c1"] if parsed.cores is None and parsed.jobs is None else []
    # Snakemake uses only the last --config
    config = ["--config", *settings, "write_local=true"]
    return [*cores, *options, *config, "--", *_RUN_TARGETS]


def _describe_strategy(strategy: Strategy) -> str:
    """Return the name, docstring and parameters of a strategy, as indented text."""
    lines = [strategy.name]
    lines += [f"    {line}".rstrip() for line in strategy.docstring.splitlines()]
    lines.append("    Parameters:")
    if strategy.units:
        lines += [f"        {name} ({unit})" for name, unit in strategy.units.items()]
    else:
        lines.append("        any, each in its own unit")
    return "\n".join(lines)
