"""Write the YAML inputs files from today's data prep results (MIC-7908).

Every data need uses `identity`. A DHS or HCES value that equals its extract rows is a
lookup. Every other value is typed in, or written to a CSV under `inputs/data/` when it
has dimensions. Run it with `python -m lsff_utils.data_prep.seed_inputs`. Delete it once
MIC-7911 retires today's results files.
"""

from __future__ import annotations

import dataclasses
import datetime
import io
import math
import pathlib
import re
import subprocess
from typing import TYPE_CHECKING

import pandas as pd
import yaml
from loguru import logger

from lsff_utils import config_utils
from lsff_utils.data_prep.inputs import layout, loader, schema
from lsff_utils.data_prep.inputs.arms import Arm
from lsff_utils.data_prep.inputs.layout import Scope

if TYPE_CHECKING:
    from typing import Any

REPO_ROOT = pathlib.Path(__file__).resolve().parents[3]
"""The root of the repository."""
DATA_PREP_DIR = REPO_ROOT / "0100_data_prep"
"""The data prep directory."""
RESULTS_DIR = DATA_PREP_DIR / "results"
"""Today's data prep results, which the seeded values come from."""
INPUTS_DIR = DATA_PREP_DIR / "inputs"
"""Where the inputs files are written."""
EXTRACTS_DIR = DATA_PREP_DIR / "extracts"
"""The extracts that the lookups read."""
GENERATED_DIR = DATA_PREP_DIR / "extraction" / "generated"
"""The generated extraction tables, which give the citations."""
DECISIONS_REVISION = "027b8acf^:0100_data_prep/extraction/integration/decisions.csv"
"""The last revision of the decisions file, which was removed in 027b8acf."""

SEED_DATE = datetime.date(2026, 12, 21)
"""The date of the seeding, for data needs that no decision covers."""
SEED_REASON = f"Seeded from the extraction build on {SEED_DATE.isoformat()}"
"""The reason of a data need that no decision covers."""
SEED_DECIDER = "engineering team"
"""The decider of a data need that no decision covers."""
SEED_SOURCE = "extraction_build"
"""The name of a source that holds a value from today's results."""
LOOKUP_TODO = "TODO: MIC-7910 remove the CSV when the lookup is supported"
"""Added to the reason of a Gates Foundation or microdata value that is seeded as a CSV."""
LOOKUP_CITATIONS = ("GF Nutrition", "DHS", "HCES")
"""Text in a citation that marks a Gates Foundation or microdata value."""

QUINTILES = {1, 2, 3, 4, 5}
"""The wealth quintiles."""
DIMENSIONS = ["scenario", "sex", "age_start", "age_end", "wealth_quintile"]
"""The dimension columns of a value's table, in the order they are written."""

HCES_CONSUMPTION_METRICS = {
    "share": ("vehicle_consumption_any", "proportion"),
    "mean": ("vehicle_consumption_amount_mean", "g/day"),
    "sd": ("vehicle_consumption_amount_sd", "g/day"),
}
"""The HCES metric and unit of each consumption data need."""
CONSUMPTION_FILES = {"share": "any", "mean": "amount/mean", "sd": "amount/sd"}
"""The results folder of each consumption data need, under `vehicle_consumption`."""
BASELINE_FILES = {
    "baseline_coverage": "any_coverage",
    "baseline_effectiveness": "effectiveness",
    "baseline_concentration": "concentration",
}
"""The results folder of each baseline data need, under `baseline_fortification`."""
INTERVENTION_FILES = {
    "intervention_coverage": "any_coverage",
    "intervention_effectiveness": "effectiveness",
    "intervention_concentration": "concentration",
}
"""The results folder of each intervention data need, under `intervention_fortification`."""

GENERATED_DATA_NEEDS = {
    "consumption.share": ("country_vehicle", "Vehicle consumption by WRA -- any", None),
    "consumption.mean": ("country_vehicle", "Vehicle consumption by WRA -- amount", "mean"),
    "consumption.sd": (
        "country_vehicle",
        "Vehicle consumption by WRA -- amount",
        "standard deviation",
    ),
    "u5_consumption.mean": (
        "country_vehicle",
        "Vehicle consumption by U5 children -- amount",
        "mean",
    ),
    "u5_consumption.sd": (
        "country_vehicle",
        "Vehicle consumption by U5 children -- amount",
        "standard deviation",
    ),
    "fortifiability": (
        "country_vehicle",
        'Vehicle "fortifiability" (essentially amount industrially produced)',
        None,
    ),
    "baseline_coverage": (
        "country_vehicle_fortificant",
        "Vehicle fortification at baseline -- any",
        None,
    ),
    "baseline_effectiveness": (
        "country_vehicle_fortificant",
        "Baseline effective % of fortified",
        None,
    ),
    "baseline_concentration": (
        "country_vehicle_fortificant",
        "Vehicle fortification at baseline -- amount among fortified",
        None,
    ),
    "intervention_coverage": (
        "scenario_definition",
        "Intervention coverage % of fortifiable",
        None,
    ),
    "intervention_effectiveness": (
        "scenario_definition",
        "Intervention effective % of fortified",
        None,
    ),
    "intervention_concentration": (
        "scenario_definition",
        "Vehicle fortification in intervention -- amount among fortified",
        None,
    ),
}
"""The generated table, `Data need` and `Data point name` that give each data need's
citation, by data need name without the fortificant."""

DECISION_DATA_NEEDS = {
    ("amount", "standard deviation"): "consumption.sd",
    ("u5_amount", "standard deviation"): "u5_consumption.sd",
    ("baseline_effectiveness", ""): "{fortificant}_baseline_effectiveness",
    ("baseline_any", ""): "{fortificant}_baseline_coverage",
    ("fortifiability", ""): "fortifiability",
}
"""The data need that a decision applies to, by the decision's need and data point name."""


@dataclasses.dataclass(frozen=True)
class Decision:
    """The decision behind a data need."""

    reason: str
    """Why the value is what it is."""
    decider: str
    """Who decided."""
    date: datetime.date
    """When it was decided."""


SEED_DECISION = Decision(SEED_REASON, SEED_DECIDER, SEED_DATE)
"""The decision of a data need that no decision covers."""


@dataclasses.dataclass
class Seed:
    """One data need's seeded value, and the table that it must resolve to."""

    name: str
    """The data need's name, such as `consumption.share` or `iron_baseline_coverage`."""
    unit: str
    """The unit of the value."""
    expected: pd.DataFrame
    """Today's values: dimension columns and `value`."""
    citation: str
    """Where the value comes from."""
    lookup: tuple[str, dict[str, Any]] | None = None
    """The lookup source and its filters, or None for a value from today's results."""
    decision: Decision = SEED_DECISION
    """The decision behind the data need."""

    @property
    def group(self) -> str | None:
        """The name of the data need's group, or None if it is not in a group."""
        return self.name.split(".")[0] if "." in self.name else None

    @property
    def short_name(self) -> str:
        """The name without the group, such as `share`."""
        return self.name.split(".")[-1]


def main() -> None:
    """Write every inputs file, then check that each loads to today's values."""
    arms = [arm for arm in loader.get_configured_arms() if arm.is_active()]
    citations = _Citations()
    decisions = _read_decisions()
    seeds_by_path: dict[str, list[Seed]] = {}
    for arm in arms:
        seeds_by_path[arm.file] = _decide(
            _seed_arm(arm, citations), arm.location, arm.vehicle, decisions
        )
    for location in sorted({arm.location for arm in arms}):
        seeds_by_path[f"{location}/{layout.LOCATION_FILE}"] = _seed_location(location)
    seeds_by_path[layout.GLOBAL_FILE] = _seed_global(arms, citations)

    for display_path, seeds in seeds_by_path.items():
        _add_lookup_todos(seeds)
        _write_file(display_path, seeds)
    _check(seeds_by_path, arms)


def _add_lookup_todos(seeds: list[Seed]) -> None:
    """Add the lookup TODO to the reason of each Gates Foundation or microdata value that
    is seeded as a CSV."""
    for seed in seeds:
        is_csv = seed.lookup is None and list(_collapse(seed.expected).columns) != ["value"]
        if is_csv and any(text in seed.citation for text in LOOKUP_CITATIONS):
            reason = seed.decision.reason.rstrip(".")
            seed.decision = dataclasses.replace(
                seed.decision, reason=f"{reason}. {LOOKUP_TODO}"
            )


def _seed_arm(arm: Arm, citations: _Citations) -> list[Seed]:
    """The seeds of an arm file."""
    location, vehicle = arm.location, arm.vehicle
    seeds = _seed_consumption(location, vehicle, citations)
    seeds.append(
        _seed_result(
            "fortifiability",
            "proportion",
            RESULTS_DIR / vehicle / "vehicle_consumption" / "fortifiability",
            location,
            citations.get("fortifiability", location, vehicle),
        )
    )
    for fortificant in arm.fortificants:
        baseline_dir = RESULTS_DIR / fortificant / vehicle / "baseline_fortification"
        for short_name, folder in BASELINE_FILES.items():
            seeds.append(
                _seed_result(
                    f"{fortificant}_{short_name}",
                    "mcg/g" if short_name.endswith("concentration") else "proportion",
                    baseline_dir / folder,
                    location,
                    citations.get(short_name, location, vehicle, fortificant),
                )
            )
        seeds.extend(_seed_full_and_partial(arm, fortificant, baseline_dir))
        for short_name, folder in INTERVENTION_FILES.items():
            seeds.append(_seed_intervention(arm, fortificant, short_name, folder, citations))
    if (location, vehicle) == ("india", "rice"):
        seeds.extend(_seed_partial_coverage_amount())
    return seeds


def _seed_consumption(location: str, vehicle: str, citations: _Citations) -> list[Seed]:
    """The seeds of the consumption and under-5 consumption groups."""
    results_dir = RESULTS_DIR / vehicle / "vehicle_consumption"
    if config_utils.consumption_from_hces(location, vehicle):
        citation = _get_microdata_citation("hces", location)
        return [
            Seed(
                f"consumption.{short_name}",
                unit,
                _read_result(results_dir / CONSUMPTION_FILES[short_name], location),
                citation,
                lookup=("hces", {"metric": metric}),
            )
            for short_name, (metric, unit) in HCES_CONSUMPTION_METRICS.items()
        ]

    seeds = []
    for short_name, folder in CONSUMPTION_FILES.items():
        table = _read_result(results_dir / folder, location)
        unit = HCES_CONSUMPTION_METRICS[short_name][1]
        is_u5 = table["age_end"] <= 5 if "age_end" in table else pd.Series(False, table.index)
        wra = table[~is_u5].reset_index(drop=True)
        seeds.append(
            Seed(
                f"consumption.{short_name}",
                unit,
                wra,
                citations.get(f"consumption.{short_name}", location, vehicle),
            )
        )
        if is_u5.any():
            seeds.append(
                Seed(
                    f"u5_consumption.{short_name}",
                    unit,
                    table[is_u5].reset_index(drop=True),
                    citations.get(f"u5_consumption.{short_name}", location, vehicle),
                )
            )
    return seeds


def _seed_full_and_partial(
    arm: Arm, fortificant: str, baseline_dir: pathlib.Path
) -> list[Seed]:
    """The full coverage seed of India rice. Raise if another arm's full coverage differs
    from its any coverage, or its partial coverage amount is not 0."""
    location = arm.location
    full = _read_result(baseline_dir / "full_coverage", location)
    if (location, arm.vehicle) == ("india", "rice"):
        citation = (
            f"{_get_microdata_citation('hces', location)} and the Gates Foundation workbook, "
            "computed in prep_extracted.ipynb"
        )
        return [Seed(f"{fortificant}_baseline_full_coverage", "proportion", full, citation)]
    any_coverage = _read_result(baseline_dir / "any_coverage", location)
    if not _tables_equal(full, any_coverage):
        raise ValueError(f"{arm.file} {fortificant}: full coverage differs from any coverage")
    for statistic in ("mean", "sd"):
        partial = _read_result(baseline_dir / "partial_coverage_amount" / statistic, location)
        if (partial["value"] != 0).any():
            raise ValueError(
                f"{arm.file} {fortificant}: partial coverage {statistic} is not 0"
            )
    return []


def _seed_partial_coverage_amount() -> list[Seed]:
    """The India rice partial coverage amount, looked up in the HCES extract."""
    baseline_dir = RESULTS_DIR / "iron" / "rice" / "baseline_fortification"
    return [
        Seed(
            f"partial_coverage_amount.{statistic}",
            "proportion",
            _read_result(baseline_dir / "partial_coverage_amount" / statistic, "india"),
            _get_microdata_citation("hces", "india"),
            lookup=("hces", {"metric": f"partial_coverage_amount_{statistic}"}),
        )
        for statistic in ("mean", "sd")
    ]


def _seed_intervention(
    arm: Arm, fortificant: str, short_name: str, folder: str, citations: _Citations
) -> Seed:
    """One intervention data need of an arm, by scenario if the arm has several."""
    tables = []
    for scenario in arm.scenarios:
        path = (
            RESULTS_DIR / fortificant / arm.vehicle / scenario / "intervention_fortification"
        )
        table = _read_result(path / folder, arm.location)
        if len(arm.scenarios) > 1:
            table = table.assign(scenario=scenario)
        tables.append(table)
    return Seed(
        f"{fortificant}_{short_name}",
        "mcg/g" if short_name.endswith("concentration") else "proportion",
        _order_columns(pd.concat(tables, ignore_index=True)),
        citations.get(short_name, arm.location, arm.vehicle, fortificant, arm.scenarios),
    )


def _seed_location(location: str) -> list[Seed]:
    """The seeds of a location file."""
    citation = _get_microdata_citation("dhs", location)
    seeds = [
        Seed(
            "wealth_quintile_probabilities",
            "proportion",
            _combine_wealth_quintile_probabilities(location),
            citation,
            decision=Decision(
                f"{SEED_REASON}. Women only: pregnant women for ages 15 to 50, and women who "
                "are not pregnant for ages 5 to 15 and 50 and over, as the pregnancy sim "
                "reads it today",
                SEED_DECIDER,
                SEED_DATE,
            ),
        ),
        *[
            Seed(
                f"hemoglobin.{statistic}",
                "g/L",
                _combine_hemoglobin(location, statistic),
                citation,
            )
            for statistic in ("mean", "sd")
        ],
        Seed(
            "birth_weight_disparities",
            "g",
            _read_result(RESULTS_DIR / "birth_weight_disparities", location),
            citation,
            lookup=("dhs", {"metric": "birth_weight_disparities"}),
        ),
    ]
    maternal_path = RESULTS_DIR / "maternal_disorders_incidence_disparities"
    if location == "nigeria":
        seeds.append(
            Seed(
                "maternal_disorders_incidence_disparities",
                "proportion",
                _read_result(maternal_path, location),
                citation,
                lookup=("dhs", {"metric": "maternal_disorders_incidence_disparities"}),
            )
        )
    elif (maternal_path / f"{location}.csv").exists():
        seeds.append(
            Seed(
                "maternal_disorders_incidence_disparities",
                "proportion",
                _read_result(maternal_path, location),
                f"{citation}, as computed by an earlier version of the DHS notebook",
                decision=Decision(
                    f"{SEED_REASON}. These values do not match the DHS extract, so today's "
                    "values are kept until the researchers review them",
                    SEED_DECIDER,
                    SEED_DATE,
                ),
            )
        )
    return seeds


def _combine_wealth_quintile_probabilities(location: str) -> pd.DataFrame:
    """The wealth quintile probabilities that the pregnancy sim reads, as a long table."""
    wide = pd.read_csv(RESULTS_DIR / "wealth_quintile_probabilities" / f"{location}.csv")
    table = wide.melt(
        id_vars=["sex", "age_start", "age_end", "pregnant"],
        var_name="wealth_quintile",
        value_name="value",
    ).astype({"wealth_quintile": int})
    table = table[table["sex"] == "Female"]
    keep = (
        (table["pregnant"] == "pregnant")
        | (table["age_end"] == 15)
        | (table["age_start"] == 50)
    )
    return _normalize(table[keep].drop(columns="pregnant"))


def _combine_hemoglobin(location: str, statistic: str) -> pd.DataFrame:
    """The hemoglobin disparities that the pregnancy sim reads, for women."""
    table = pd.read_csv(
        RESULTS_DIR / "hemoglobin" / f"{statistic}_disparities" / f"{location}.csv"
    )
    table = table[table["sex"] == "Female"]
    keep = (table["pregnant"] == "pregnant") | (table["age_end"] == 15)
    return _normalize(table[keep].drop(columns="pregnant"))


def _seed_global(arms: list[Arm], citations: _Citations) -> list[Seed]:
    """The seeds of the global file."""
    hb_effects = pd.read_csv(RESULTS_DIR / "iron" / "fortification_hemoglobin_effects.csv")
    bw_effects = pd.read_csv(RESULTS_DIR / "iron" / "fortification_birthweight_effects.csv")
    iron_vehicles = sorted({arm.vehicle for arm in arms if "iron" in arm.fortificants})
    seeds = [
        Seed(
            f"{vehicle}_hb_effect",
            "g/L",
            _normalize(hb_effects[hb_effects["vehicle_name"] == vehicle]),
            citations.get_effect("hemoglobin", vehicle),
        )
        for vehicle in iron_vehicles
    ]
    if bw_effects["value"].nunique() != 1:
        raise ValueError("the birth weight effect differs by vehicle")
    seeds.append(
        Seed(
            "bw_effect",
            "g/(mg/person-day)",
            _normalize(bw_effects.head(1)),
            citations.get_effect("birthweight", None),
        )
    )
    return seeds


def _seed_result(
    name: str, unit: str, results_dir: pathlib.Path, location: str, citation: str
) -> Seed:
    """A data need whose value is today's result in one results folder."""
    return Seed(name, unit, _read_result(results_dir, location), citation)


def _read_result(results_dir: pathlib.Path, location: str) -> pd.DataFrame:
    """One location's table in a results folder."""
    return _normalize(pd.read_csv(results_dir / f"{location}.csv"))


def _normalize(table: pd.DataFrame) -> pd.DataFrame:
    """The table without `vehicle_name`, with `sex` in lowercase and its columns in order."""
    table = table.drop(columns=["vehicle_name"], errors="ignore")
    if "sex" in table:
        table = table.assign(sex=table["sex"].str.lower())
    return _order_columns(table).reset_index(drop=True)


def _order_columns(table: pd.DataFrame) -> pd.DataFrame:
    """The table with its dimension columns in order, then `value`. Raise on another column."""
    unknown = set(table.columns) - {*DIMENSIONS, "value"}
    if unknown:
        raise ValueError(f"table has columns that are not dimensions: {sorted(unknown)}")
    return table[[column for column in DIMENSIONS if column in table] + ["value"]]


def _tables_equal(first: pd.DataFrame, second: pd.DataFrame) -> bool:
    """Whether two tables have the same rows and values."""
    dimensions = [column for column in first.columns if column != "value"]
    if list(first.columns) != list(second.columns):
        return False
    first, second = (
        t.sort_values(dimensions).reset_index(drop=True) for t in (first, second)
    )
    return first.equals(second)


def _collapse(table: pd.DataFrame) -> pd.DataFrame:
    """The table without `wealth_quintile` or `scenario` where the value does not vary by it."""
    for dimension in ("wealth_quintile", "scenario"):
        if dimension not in table:
            continue
        others = [column for column in table.columns if column not in (dimension, "value")]
        groups = table.groupby(others) if others else [((), table)]
        if all(group["value"].nunique() == 1 for _, group in groups):
            table = table.drop(columns=dimension).drop_duplicates().reset_index(drop=True)
    return table


def _get_microdata_citation(survey: str, location: str) -> str:
    """The citation of a survey, such as `Nigeria DHS 2023-2024`."""
    survey_round = config_utils.get_config()["microdata"][survey][location]["round"]
    return f"{location.title()} {survey.upper()} {survey_round}"


class _Citations:
    """The citations of today's values, from the `Data source` column of the generated
    extraction tables."""

    def __init__(self) -> None:
        """Read the generated tables."""
        self._tables = {
            name: pd.read_csv(GENERATED_DIR / f"{name}.csv")
            for name in (
                "country_vehicle",
                "country_vehicle_fortificant",
                "scenario_definition",
            )
        }
        self._vehicle = pd.read_csv(GENERATED_DIR / "vehicle.csv")

    def get(
        self,
        name: str,
        location: str,
        vehicle: str,
        fortificant: str | None = None,
        scenarios: tuple[str, ...] | None = None,
    ) -> str:
        """The citation of an arm's data need, by its name without the fortificant."""
        table_name, data_need, data_point_name = GENERATED_DATA_NEEDS[name]
        table = self._tables[table_name]
        rows = table[
            (table["Country"].str.lower() == location)
            & (table["Vehicle"].str.lower() == vehicle)
            & (table["Data need"] == data_need)
        ]
        if data_point_name is not None:
            rows = rows[rows["Data point name"] == data_point_name]
        if fortificant is not None:
            rows = rows[rows["Fortificant"].str.lower() == fortificant]
        if scenarios is not None:
            rows = rows[rows["Scenario"].map(_get_scenario_name).isin(scenarios)]
        return self._join(rows, f"{location} {vehicle} {name}")

    def get_effect(self, outcome: str, vehicle: str | None) -> str:
        """The citation of an iron effect size on `hemoglobin` or `birthweight`."""
        table = self._vehicle
        rows = table[table["Data need"].str.endswith(f"effect on {outcome}")]
        if vehicle is not None:
            rows = rows[rows["Vehicle"].str.lower() == vehicle]
        return self._join(rows, f"{vehicle} {outcome} effect")

    @staticmethod
    def _join(rows: pd.DataFrame, described: str) -> str:
        """The rows' sources, joined. Raise if there are none."""
        sources = sorted(set(rows["Data source"].dropna()))
        if not sources:
            raise ValueError(f"no generated table row gives the citation of {described}")
        return "; ".join(sources)


def _get_scenario_name(scenario: str) -> str:
    """A scenario as the config names it: `Intervention - 25% NRV` is `intervention_25_nrv`."""
    return re.sub(r"\W+", "_", scenario.lower()).strip("_")


def _read_decisions() -> pd.DataFrame:
    """The active decisions, from the last revision of the decisions file."""
    text = subprocess.run(
        ["git", "show", DECISIONS_REVISION],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    decisions = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    return decisions[decisions["status"] == "active"]


def _decide(
    seeds: list[Seed], location: str, vehicle: str, decisions: pd.DataFrame
) -> list[Seed]:
    """The seeds, with the decision of each active decision that covers one."""
    rows = decisions[
        (decisions["country"].str.lower() == location)
        & (decisions["vehicle"].str.lower() == vehicle)
    ]
    seeds_by_name = {seed.name: seed for seed in seeds}
    for row in rows.to_dict("records"):
        template = DECISION_DATA_NEEDS[(str(row["need"]), str(row["data_point_name"]))]
        fortificant = str(row["fortificant"]).lower()
        fortificants = (
            [fortificant]
            if fortificant
            else sorted(
                {name.split("_")[0] for name in seeds_by_name if "_baseline_" in name}
            )
        )
        month, day, year = (int(part) for part in str(row["date"]).split("/"))
        decision = Decision(
            str(row["rationale"]),
            str(row["decided_by"]),
            datetime.date(2000 + year, month, day),
        )
        for fortificant in fortificants:
            name = template.format(fortificant=fortificant)
            if name not in seeds_by_name:
                raise ValueError(f"decision {row['decision_id']} covers no data need: {name}")
            seeds_by_name[name].decision = decision
    return seeds


class _NoAliasDumper(yaml.SafeDumper):
    """A YAML dumper that writes a repeated value out each time, since the loader refuses
    aliases."""

    def ignore_aliases(self, data: Any) -> bool:
        """Never write an alias."""
        return True


def _write_file(display_path: str, seeds: list[Seed]) -> None:
    """Write one inputs file, and the CSV of each seed whose value has dimensions."""
    entries: dict[str, dict[str, Any]] = {}
    for seed in seeds:
        source_name, source, reference = _build_source(display_path, seed)
        if seed.group is None:
            entries[seed.name] = {
                **_decision_fields(seed.decision),
                "compute_strategy": "identity",
                "parameters": {"value": reference},
                "sources": {source_name: source},
            }
            continue
        group = entries.setdefault(
            seed.group, {**_decision_fields(SEED_DECISION), "sources": {}, "data_needs": {}}
        )
        if source_name in group["sources"]:
            group["sources"][source_name]["values"].update(source["values"])
        else:
            group["sources"][source_name] = source
        data_need: dict[str, Any] = {}
        if seed.decision != SEED_DECISION:
            data_need.update(_decision_fields(seed.decision))
        data_need.update({"compute_strategy": "identity", "parameters": {"value": reference}})
        group["data_needs"][seed.short_name] = data_need

    scope = Scope.from_path(display_path)
    blocks = [
        yaml.dump(
            {name: entry},
            Dumper=_NoAliasDumper,
            sort_keys=False,
            allow_unicode=True,
            width=100,
        )
        for name, entry in entries.items()
    ]
    path = INPUTS_DIR / display_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(schema.get_schema_line(scope) + "\n" + "\n".join(blocks))
    logger.info(f"Wrote {path.relative_to(REPO_ROOT)}")


def _build_source(display_path: str, seed: Seed) -> tuple[str, dict[str, Any], str]:
    """The source of a seed: its name, its fields, and the reference that a parameter gives."""
    source: dict[str, Any]
    if seed.lookup is not None:
        survey, filters = seed.lookup
        value_name = seed.short_name
        source = {
            "citation": seed.citation,
            "values": {value_name: {**filters, "units": seed.unit}},
        }
        return survey, source, f"{survey}.{value_name}"

    source_name = seed.short_name if seed.group else SEED_SOURCE
    table = _collapse(seed.expected)
    source = {"citation": seed.citation}
    if list(table.columns) == ["value"]:
        source["value"] = float(table["value"].iloc[0])
    else:
        source["file"] = _write_data_file(display_path, seed.name, table)
    source["units"] = seed.unit
    return source_name, source, source_name


def _write_data_file(display_path: str, name: str, table: pd.DataFrame) -> str:
    """Write a value's table to a CSV under `inputs/data/`, and return its file name."""
    prefix = display_path.removesuffix(".yaml").replace("/location", "").replace("/", "_")
    file_name = f"{prefix}_{name.replace('.', '_')}.csv"
    dimensions = [column for column in table.columns if column != "value"]
    path = INPUTS_DIR / layout.DATA_DIR / file_name
    path.parent.mkdir(parents=True, exist_ok=True)
    table.sort_values(dimensions).to_csv(path, index=False)
    return file_name


def _decision_fields(decision: Decision) -> dict[str, Any]:
    """The decision fields of a data need or a group."""
    return {
        "reason": decision.reason,
        "decider": decision.decider,
        "date_of_decision": decision.date,
    }


def _check(seeds_by_path: dict[str, list[Seed]], arms: list[Arm]) -> None:
    """Load the written files, and raise if a data need does not resolve to today's values."""
    inputs = loader.load_inputs(INPUTS_DIR, EXTRACTS_DIR)
    problems = []
    for arm in arms:
        needs = inputs[(arm.location, arm.vehicle)]
        for display_path in (arm.file, arm.location_file, layout.GLOBAL_FILE):
            for seed in seeds_by_path[display_path]:
                table = needs[seed.name].parameters["value"].table
                problem = _compare(table, seed.expected)
                if problem:
                    problems.append(f"{arm.file} {seed.name}: {problem}")
    if problems:
        raise ValueError("seeded values differ from today's:\n" + "\n".join(problems))
    logger.info("Every seeded data need loads to today's values")


def _compare(resolved: pd.DataFrame, expected: pd.DataFrame) -> str | None:
    """Why a resolved table differs from today's, or None if every value matches."""
    resolved, expected = _as_keys(resolved), _as_keys(expected)
    extra = set(resolved.columns) - set(expected.columns)
    if extra:
        return f"has dimensions that today's table does not: {sorted(extra)}"
    keys = [column for column in resolved.columns if column != "value"]
    if keys:
        merged = expected.merge(resolved, on=keys, how="left", suffixes=("", "_resolved"))
    else:
        merged = expected.assign(value_resolved=resolved["value"].iloc[0])
    if merged["value_resolved"].isna().any():
        return f"{merged['value_resolved'].isna().sum()} of today's rows have no value"
    if not all(
        math.isclose(a, b, rel_tol=1e-9) for a, b in zip(merged.value, merged.value_resolved)
    ):
        return "values differ"
    return None


def _as_keys(table: pd.DataFrame) -> pd.DataFrame:
    """The table with each dimension as a string, so the tables can be merged."""
    table = table.copy()
    for column in table.columns:
        if column == "value":
            table[column] = table[column].astype(float)
        elif column in ("age_start", "age_end", "wealth_quintile"):
            table[column] = table[column].astype(float).map(lambda number: f"{number:g}")
        else:
            table[column] = table[column].astype(str)
    return table


if __name__ == "__main__":
    main()
