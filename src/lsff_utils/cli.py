"""The `lsff` commands, which check and run data prep."""

from __future__ import annotations

import argparse
import contextlib
import os
import subprocess
import sys
from typing import TYPE_CHECKING

import click

from lsff_utils import paths
from lsff_utils.data_prep import arms
from lsff_utils.data_prep.compute.strategies import StrategyRegistry
from lsff_utils.data_prep.inputs import InputError, load_all_inputs, load_microdata_settings

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from lsff_utils.data_prep.compute.strategies import Strategy

_EXTRACT_TARGETS = ("extracts",)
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
    """Take new extracts, check the YAML inputs, then run data prep and check its results.

    SNAKEMAKE_OPTIONS go to Snakemake, such as -n for a dry run. The default is -c1. Put
    --config last.
    """
    parsed = _parse_snakemake_options(snakemake_options)
    with _print_problems():
        # The Snakefile reads these settings when it starts
        load_microdata_settings(paths.DATA_PREP_INPUTS_ROOT)
    # Validation looks values up in the extracts, so take the new ones first
    _run_snakemake(snakemake_options, parsed, _EXTRACT_TARGETS)
    try:
        _validate_inputs()
    except click.ClickException as error:
        # A dry run takes no extracts, so the inputs can need one that does not exist yet
        if not parsed.dryrun:
            raise
        click.echo(f"Warning: {error.message}", err=True)
    _run_snakemake(snakemake_options, parsed, _RUN_TARGETS)


@lsff.command()
def strategies() -> None:
    """List the compute strategies, with their parameters and units."""
    registry = StrategyRegistry()
    names = registry.get_strategy_names()
    click.echo("\n\n".join(_describe_strategy(registry.get_strategy(name)) for name in names))


def _validate_inputs() -> None:
    """Load every inputs file. Print the problems and exit with 1 if there are any."""
    with _print_problems():
        needs_by_file = load_all_inputs(
            paths.DATA_PREP_INPUTS_ROOT, paths.DATA_PREP_EXTRACTS_ROOT
        )
    click.echo(f"The YAML inputs are valid ({len(needs_by_file)} files).")


@contextlib.contextmanager
def _print_problems() -> Iterator[None]:
    """Print the problems that the block finds in the inputs, and exit with 1."""
    try:
        arms.get_configured_arms()
    except ValueError as error:
        raise click.ClickException(f"The arm list in 0050_config is not valid: {error}")
    try:
        yield
    except InputError as error:
        # A path from the current directory is a link in the VS Code terminal
        inputs_dir = os.path.relpath(paths.DATA_PREP_INPUTS_ROOT)
        for problem in error.problems:
            click.echo(f"{inputs_dir}/{problem}", err=True)
        raise click.ClickException(f"{len(error.problems)} problem(s) in the YAML inputs")


def _parse_snakemake_options(options: Sequence[str]) -> argparse.Namespace:
    """Return the options as Snakemake reads them. Raise UsageError if they set `write_local`."""
    # Not every install has Snakemake, and the other commands do not need it
    from snakemake.cli import get_argument_parser

    parsed: argparse.Namespace = get_argument_parser().parse_args(list(options))
    if any(setting.startswith("write_local=") for setting in parsed.config or []):
        raise click.UsageError(
            "write_local cannot be set, because data prep writes only to the repository"
        )
    return parsed


def _run_snakemake(
    options: Sequence[str], parsed: argparse.Namespace, targets: Sequence[str]
) -> None:
    """Run Snakemake for the targets. Exit with its exit code if it fails."""
    args = _build_snakemake_args(options, parsed, targets)
    command = [sys.executable, "-m", "snakemake", *args]
    exit_code = subprocess.run(command, cwd=paths.REPO_ROOT).returncode
    if exit_code:
        sys.exit(exit_code)


def _build_snakemake_args(
    options: Sequence[str], parsed: argparse.Namespace, targets: Sequence[str]
) -> list[str]:
    """Return the Snakemake arguments: the user's options, the defaults and the targets."""
    # --jobs also sets the number of cores, unless --cores is given
    cores = ["-c1"] if parsed.cores is None and parsed.jobs is None else []
    # Snakemake uses only the last --config. Data prep writes only to the repository, but
    # without write_local=true the root Snakefile needs the team drive
    config = ["--config", *(parsed.config or []), "write_local=true"]
    return [*cores, *options, *config, "--", *targets]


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
