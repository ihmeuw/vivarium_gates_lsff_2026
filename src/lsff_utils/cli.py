"""The `lsff` commands, which check and run data prep."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import TYPE_CHECKING

import click

from lsff_utils import paths
from lsff_utils.data_prep.compute.strategies import StrategyRegistry
from lsff_utils.data_prep.inputs import InputError, load_all_inputs

if TYPE_CHECKING:
    from collections.abc import Sequence

    from lsff_utils.data_prep.compute.strategies import Strategy

_RUN_TARGETS = ("etl", "check_data_prep_results")
_CONFIG_FLAGS = ("--config", "-C")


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
    """Return the Snakemake arguments: the defaults, the user's options and the targets."""
    # Snakemake uses the last value of a repeated option, so the user's --cores wins
    return ["-c1", *_add_write_local(options), "--", *_RUN_TARGETS]


def _add_write_local(options: Sequence[str]) -> list[str]:
    """Return the options with `write_local=true` in `--config`.

    Data prep writes only to the repository, but without this setting the root Snakefile
    needs the team drive. It goes into the user's own `--config`, because Snakemake uses only
    the last one. Raise UsageError if the options give `write_local`.
    """
    args: list[str] = []
    for option in options:
        flag, equals, setting = option.partition("=")
        # Split `--config=name=value`, so that another setting can follow the flag
        args += [flag, setting] if flag in _CONFIG_FLAGS and equals else [option]
    if any(arg.startswith("write_local=") for arg in args):
        raise click.UsageError(
            "write_local cannot be set, because data prep writes only to the repository"
        )
    config_positions = [index for index, arg in enumerate(args) if arg in _CONFIG_FLAGS]
    if not config_positions:
        return [*args, "--config", "write_local=true"]
    after_flag = config_positions[-1] + 1
    return [*args[:after_flag], "write_local=true", *args[after_flag:]]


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
