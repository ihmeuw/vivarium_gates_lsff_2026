"""Our spellings of the labels in the GF and literature workbooks, and helpers to map them."""

import hashlib
import math
from typing import Any

CV = "country_vehicle"
"""The table of country and vehicle data needs in the old build."""
CVF = "country_vehicle_fortificant"
"""The table of country, vehicle and fortificant data needs in the old build."""
SCEN = "scenario_definition"
"""The table of intervention scenario data needs in the old build."""
VEH = "vehicle"
"""The table of vehicle effect sizes in the old build."""

NEEDS = {
    "any": (CV, "Vehicle consumption by WRA -- any"),
    "amount": (CV, "Vehicle consumption by WRA -- amount"),
    "u5_any": (CV, "Vehicle consumption by U5 children -- any"),
    "u5_amount": (CV, "Vehicle consumption by U5 children -- amount"),
    "fortifiability": (
        CV,
        'Vehicle "fortifiability" (essentially amount industrially produced)',
    ),
    "baseline_any": (CVF, "Vehicle fortification at baseline -- any"),
    "baseline_concentration": (
        CVF,
        "Vehicle fortification at baseline -- amount among fortified",
    ),
    "baseline_effectiveness": (CVF, "Baseline effective % of fortified"),
    "intervention_coverage": (SCEN, "Intervention coverage % of fortifiable"),
    "intervention_effectiveness": (SCEN, "Intervention effective % of fortified"),
    "intervention_concentration": (
        SCEN,
        "Vehicle fortification in intervention -- amount among fortified",
    ),
    "hb_effect": (VEH, "Iron fortification/consumption effect on hemoglobin"),
    "bw_effect": (VEH, "Iron fortification/consumption effect on birthweight"),
}
"""Data need alias to its table and its full text in the literature workbook."""

QUINTILES = ["Lowest", "Second", "Middle", "Fourth", "Highest"]
"""Our wealth quintile labels, lowest first."""
ALL_SAME = "All (assumed same)"
"""The label for a value that applies to every quintile or sex."""

TYPO_FIXES = {
    "nigera": "nigeria",
    "fortication": "fortification",
}
"""Spelling fixes for hand extractions, applied before labels are looked up."""

COUNTRIES = {"nigeria": "Nigeria", "ethiopia": "Ethiopia", "india": "India"}
"""Normalised country label to our spelling."""
VEHICLES = {
    "wheat": "Wheat",
    "wheat flour": "Wheat",
    "rice": "Rice",
    "salt": "Salt",
    "salt (dfs)": "Salt",
    "salt/dfs": "Salt",
    "bouillon": "Bouillon",
    "edible oil": "Oil",
    "oil": "Oil",
    "maize flour": "Maize",
    "maize": "Maize",
}
"""Normalised vehicle label to our spelling."""
FORTIFICANTS = {"iron": "Iron", "folate": "Folate", "folic acid": "Folate", "fa": "Folate"}
"""Normalised fortificant label to our spelling."""
QUINTILE_LABELS = {
    "lowest": "Lowest",
    "poorest": "Lowest",
    "second": "Second",
    "2nd": "Second",
    "middle": "Middle",
    "third": "Middle",
    "3rd": "Middle",
    "fourth": "Fourth",
    "4th": "Fourth",
    "highest": "Highest",
    "wealthiest": "Highest",
    "richest": "Highest",
    "total": "Total",
    "all": "Total",
    "national": "Total",
    "all (assumed same)": ALL_SAME,
}
"""Normalised wealth quintile label to our spelling."""


def norm(x: Any) -> str:
    """Case- and space-insensitive comparison key ('' for missing)."""
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return ""
    return " ".join(str(x).split()).lower()


def fix_typos(text: Any) -> str:
    """The normalised text with known misspellings fixed."""
    out = norm(text)
    for wrong, right in TYPO_FIXES.items():
        out = out.replace(wrong, right)
    return out


def canonical(mapping: dict[str, str], value: Any) -> tuple[str | None, str]:
    """Map a raw label to our spelling; returns (canonical or None, raw stripped)."""
    key = fix_typos(value)
    return mapping.get(key), " ".join(str(value).split()) if value is not None else ""


def need_alias(text: Any) -> str | None:
    """Alias for a data need given an alias or full text (typo-tolerant); None if unknown."""
    key = fix_typos(text)
    if key in NEEDS:
        return key
    for alias, (_, full) in NEEDS.items():
        if norm(full) == key:
            return alias
    return None


def stable_id(prefix: str, *parts: Any) -> str:
    """An ID made from a hash of the normalised parts."""
    digest = hashlib.sha1("|".join(norm(p) for p in parts).encode()).hexdigest()[:8]
    return f"{prefix}:{digest}"
