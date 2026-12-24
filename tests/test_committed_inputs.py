"""Rules that the committed inputs files under `0100_data_prep/inputs/` follow."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from lsff_utils.data_prep.inputs import fields
from lsff_utils.data_prep.layout import DATA_DIR

INPUTS_DIR = Path(__file__).resolve().parents[1] / "0100_data_prep" / "inputs"
GATES_FOUNDATION = re.compile(r"\bGF\b|Gates\s+Foundation", re.IGNORECASE)


def test_no_gates_foundation_value_is_typed_in() -> None:
    """No source that gives a `value` or a `file` cites the Gates Foundation workbook, in
    any committed inputs file."""
    typed_in = [
        f"{place}: {name}"
        for place, name, source in _get_committed_sources()
        if name not in fields.LOOKUP_SOURCES
        and GATES_FOUNDATION.search(str(source.get("citation", "")))
    ]
    assert not typed_in, f"use a gates_foundation lookup for: {typed_in}"


def test_every_inputs_csv_is_used() -> None:
    """Each CSV in `0100_data_prep/inputs/data/` is the `file` of a source in a committed
    inputs file."""
    used = set()
    for _, name, source in _get_committed_sources():
        if name in fields.LOOKUP_SOURCES:
            continue
        for value in [source, *source.get("values", {}).values()]:
            if "file" in value:
                used.add(value["file"])
    data_dir = INPUTS_DIR / DATA_DIR
    committed = {path.relative_to(data_dir).as_posix() for path in data_dir.rglob("*.csv")}
    unused = sorted(committed - used)
    assert not unused, f"no source uses these files: {unused}"


def _get_committed_sources() -> list[tuple[str, str, dict[str, Any]]]:
    """Every source of a data need or a group in the committed inputs files.

    Each one is its place, such as `india/salt.yaml: fortifiability`, its name and its
    mapping in the YAML. Fail if there are none.
    """
    sources = []
    for path in sorted(INPUTS_DIR.rglob("*.yaml")):
        contents = yaml.safe_load(path.read_text()) or {}
        for owner_name, owner in contents.items():
            if owner_name == fields.MICRODATA_KEY:
                continue
            place = f"{path.relative_to(INPUTS_DIR).as_posix()}: {owner_name}"
            sources += [(place, name, source) for name, source in owner["sources"].items()]
    assert sources, f"no inputs file in {INPUTS_DIR} has a source"
    return sources
