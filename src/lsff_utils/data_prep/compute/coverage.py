"""Data needs for coverage that are calculated from other data needs of one arm.

A compute strategy sees only the sources of its own data need, so these are calculated
after the compute strategies have run.

Coverage is a share of the people who eat the vehicle. *Any* coverage is the share for whom
at least some of what they eat is fortified, and *full* coverage is the share for whom all
of it is. The *partial coverage amount* is the fraction that is fortified for the people in
between. *Current* coverage is the fraction of the vehicle that is fortified at baseline,
over everyone who eats it. *Effective* coverage also counts the people who do not eat the
vehicle, and the fortified food that has no effect.

Every table has dimension columns, such as `sex`, and `value`. A value applies to every
entry of a dimension that its table does not have.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from lsff_utils.data_prep.compute import strategies
from lsff_utils.data_prep.data_need import DataNeed

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from lsff_utils.data_prep.arms import Arm

_CONSUMPTION_SHARE = "consumption.share"
_FORTIFIABILITY = "fortifiability"
_BASELINE_FULL_COVERAGE = "{fortificant}_baseline_full_coverage"
_BASELINE_EFFECTIVE_COVERAGE = "{fortificant}_baseline_effective_coverage"
_INTERVENTION_EFFECTIVE_COVERAGE = "{fortificant}_intervention_effective_coverage"
_PARTIAL_MEAN = "partial_coverage_amount.mean"
_PARTIAL_SD = "partial_coverage_amount.sd"
_POPULATION_DIMENSIONS = ("sex", "age_start", "age_end")


def get_coverage_names(fortificants: Sequence[str]) -> list[str]:
    """Return the names of the coverage data needs that every arm has.

    For each fortificant they are `{fortificant}_baseline_full_coverage`,
    `{fortificant}_baseline_effective_coverage` and
    `{fortificant}_intervention_effective_coverage`. The arm also has
    `partial_coverage_amount.mean` and `partial_coverage_amount.sd`, which are the same for
    every fortificant. `calculate_coverage_needs` calculates each one that the arm's inputs
    file does not give.
    """
    names = []
    for fortificant in fortificants:
        names += [
            _BASELINE_FULL_COVERAGE.format(fortificant=fortificant),
            _BASELINE_EFFECTIVE_COVERAGE.format(fortificant=fortificant),
            _INTERVENTION_EFFECTIVE_COVERAGE.format(fortificant=fortificant),
        ]
    return [*names, _PARTIAL_MEAN, _PARTIAL_SD]


def calculate_coverage_needs(needs: Mapping[str, DataNeed], arm: Arm) -> list[DataNeed]:
    """Return the coverage data needs of an arm that its inputs file does not give.

    They are its effective coverage, and its full coverage and partial coverage amount if
    the file gives neither.

    An arm that gives neither full coverage nor a partial coverage amount has nobody who is
    partly covered. Its full coverage is its any coverage, and its partial coverage amount
    has a mean and SD of 0, which apply to nobody.

    Parameters
    ----------
    needs
        The computed data needs of the arm's inputs file, by name. They are not changed.
        They must include every data need that the arm requires, which `load_inputs` checks.
    arm
        The arm.

    Raises
    ------
    ValueError
        If the arm gives some but not all of the full coverage of each fortificant and the
        mean and SD of the partial coverage amount. The message names the missing data
        needs. Also if a calculation raises, such as for a target coverage below the current
        coverage. The message names the data need that failed. Each message names the arm's
        inputs file.
    """
    results = _add_partial_coverage_defaults(
        {name: need.table for name, need in needs.items()}, arm
    )
    for fortificant in arm.fortificants:
        name = _BASELINE_EFFECTIVE_COVERAGE.format(fortificant=fortificant)
        try:
            current_coverage = calculate_current_coverage(
                any_coverage=results[f"{fortificant}_baseline_any_coverage"],
                full_coverage=results[
                    _BASELINE_FULL_COVERAGE.format(fortificant=fortificant)
                ],
                partial_mean=results[_PARTIAL_MEAN],
            )
            results[name] = calculate_baseline_effective_coverage(
                consumption_share=results[_CONSUMPTION_SHARE],
                current_coverage=current_coverage,
                effectiveness=results[f"{fortificant}_baseline_effectiveness"],
            )
            name = _INTERVENTION_EFFECTIVE_COVERAGE.format(fortificant=fortificant)
            results[name] = calculate_intervention_effective_coverage(
                consumption_share=results[_CONSUMPTION_SHARE],
                current_coverage=current_coverage,
                intervention_coverage=results[f"{fortificant}_intervention_coverage"],
                fortifiability=results[_FORTIFIABILITY],
                effectiveness=results[f"{fortificant}_intervention_effectiveness"],
            )
        except ValueError as error:
            raise ValueError(f"{arm.file}: cannot calculate '{name}': {error}") from error
    return [
        DataNeed(name, arm.file, table)
        for name, table in results.items()
        if name not in needs
    ]


def calculate_current_coverage(
    any_coverage: pd.DataFrame, full_coverage: pd.DataFrame, partial_mean: pd.DataFrame
) -> pd.DataFrame:
    """Return the fraction of the vehicle that is fortified at baseline.

    It is full coverage + (any coverage - full coverage) x partial coverage amount mean.

    Raises
    ------
    ValueError
        If full coverage is above any coverage for any entry, or if two tables have different
        entries for a dimension that they share.
    """
    dimensions, combined = _combine_tables(
        {
            "any coverage": any_coverage,
            "full coverage": full_coverage,
            "partial coverage amount mean": partial_mean,
        }
    )
    partly_covered = combined["any coverage"] - combined["full coverage"]
    is_too_high = (partly_covered < 0) & ~np.isclose(
        combined["any coverage"], combined["full coverage"]
    )
    if is_too_high.any():
        entries = combined.loc[is_too_high, [*dimensions, "any coverage", "full coverage"]]
        raise ValueError(
            f"full coverage is above any coverage for: {entries.to_dict('records')}"
        )
    values = (
        combined["full coverage"] + partly_covered * combined["partial coverage amount mean"]
    )
    return combined[dimensions].assign(**{strategies.VALUE: values})


def calculate_baseline_effective_coverage(
    consumption_share: pd.DataFrame,
    current_coverage: pd.DataFrame,
    effectiveness: pd.DataFrame,
) -> pd.DataFrame:
    """Return consumption share x current coverage x effectiveness.

    A consumption share of only one sex and age group, such as women aged 15 to 50, applies
    to everyone.

    Raises
    ------
    ValueError
        If two tables have different entries for a dimension that they share.
    """
    return _calculate_effective_coverage(consumption_share, current_coverage, effectiveness)


def calculate_intervention_effective_coverage(
    consumption_share: pd.DataFrame,
    current_coverage: pd.DataFrame,
    intervention_coverage: pd.DataFrame,
    fortifiability: pd.DataFrame,
    effectiveness: pd.DataFrame,
) -> pd.DataFrame:
    """Return consumption share x target coverage x effectiveness.

    The target coverage is intervention coverage x fortifiability. Where it is equal to the
    current coverage within the tolerance of `numpy.isclose`, the current coverage is used.
    A consumption share of only one sex and age group applies to everyone. The result has a
    `scenario` column only if one of the intervention tables has it.

    Raises
    ------
    ValueError
        If the target coverage is below the current coverage for any entry, or if two tables
        have different entries for a dimension that they share. For a target that is too
        low, the message gives the entries, including the scenario if there is one.
    """
    dimensions, combined = _combine_tables(
        {
            "current coverage": current_coverage,
            "intervention coverage": intervention_coverage,
            "fortifiability": fortifiability,
        }
    )
    current = combined["current coverage"]
    target = combined["intervention coverage"] * combined["fortifiability"]
    is_close = np.isclose(target, current)
    is_too_low = ~(is_close | (target > current))
    if is_too_low.any():
        entries = combined[dimensions].assign(target=target, current=current)[is_too_low]
        raise ValueError(
            "the target coverage is below the current coverage for: "
            f"{entries.to_dict('records')}"
        )
    target_coverage = combined[dimensions].assign(
        **{strategies.VALUE: target.mask(is_close, current)}
    )
    return _calculate_effective_coverage(consumption_share, target_coverage, effectiveness)


def _add_partial_coverage_defaults(
    tables: Mapping[str, pd.DataFrame], arm: Arm
) -> dict[str, pd.DataFrame]:
    """Return the tables, with full coverage and the partial coverage amount if not given.

    Raise ValueError if the arm gives only some of them.
    """
    results = dict(tables)
    names = [
        _BASELINE_FULL_COVERAGE.format(fortificant=fortificant)
        for fortificant in arm.fortificants
    ]
    names += [_PARTIAL_MEAN, _PARTIAL_SD]
    missing = [name for name in names if name not in tables]
    if not missing:
        return results
    if len(missing) < len(names):
        given = [name for name in names if name in tables]
        raise ValueError(
            f"{arm.file}: the arm gives {given} but not {missing}. Give all of them, or none if nobody "
            "is partly covered."
        )
    for fortificant in arm.fortificants:
        any_coverage = tables[f"{fortificant}_baseline_any_coverage"]
        results[_BASELINE_FULL_COVERAGE.format(fortificant=fortificant)] = any_coverage.copy()
    for name in (_PARTIAL_MEAN, _PARTIAL_SD):
        results[name] = pd.DataFrame({strategies.VALUE: [0.0]})
    return results


def _calculate_effective_coverage(
    consumption_share: pd.DataFrame, coverage: pd.DataFrame, effectiveness: pd.DataFrame
) -> pd.DataFrame:
    """Return consumption share x coverage x effectiveness.

    A consumption share of only one sex and age group applies to everyone.
    """
    population = [name for name in _POPULATION_DIMENSIONS if name in consumption_share]
    if population and len(consumption_share[population].drop_duplicates()) == 1:
        consumption_share = consumption_share.drop(columns=population)
    dimensions, combined = _combine_tables(
        {
            "consumption share": consumption_share,
            "coverage": coverage,
            "effectiveness": effectiveness,
        }
    )
    values = combined["consumption share"] * combined["coverage"] * combined["effectiveness"]
    return combined[dimensions].assign(**{strategies.VALUE: values})


def _combine_tables(tables: Mapping[str, pd.DataFrame]) -> tuple[list[str], pd.DataFrame]:
    """Return every dimension of the tables, and one table with a value column for each.

    The value column of each table has the table's name in `tables`. The combined table has
    a row for each combination of the dimensions, sorted by them. Raise ValueError if the
    tables have different entries for the dimensions that they share.
    """
    dimensions: list[str] = []
    combined = pd.DataFrame(index=[0])
    for name, table in tables.items():
        own = [column for column in table.columns if column != strategies.VALUE]
        shared = [dimension for dimension in own if dimension in dimensions]
        values = table.rename(columns={strategies.VALUE: name})
        if shared:
            # An inner merge drops the entries that only one side has, so check them first
            entries = set(table[shared].itertuples(index=False, name=None))
            other_entries = set(combined[shared].itertuples(index=False, name=None))
            if entries != other_entries:
                raise ValueError(
                    f"the {name} table has different entries for {shared} from the tables "
                    f"before it. Only it has {sorted(entries - other_entries, key=str)}, and "
                    f"only they have {sorted(other_entries - entries, key=str)}."
                )
            combined = combined.merge(values, on=shared)
        else:
            combined = combined.merge(values, how="cross")
        dimensions += [dimension for dimension in own if dimension not in shared]
    dimensions.sort()
    if dimensions:
        combined = combined.sort_values(dimensions, ignore_index=True)
    return dimensions, combined
