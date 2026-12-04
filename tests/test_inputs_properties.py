import itertools
import pathlib
import re
import shutil
import tempfile

import pandas as pd
import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as gen

from lsff_utils.data_prep.inputs import InputError
from lsff_utils.data_prep.inputs.resolve import broadcast, convert_units, resolve_value
from lsff_utils.data_prep.strategies import UNITS
from tests.conftest import SAMPLE_INPUTS, load

pytestmark = pytest.mark.xfail(reason="not implemented: MIC-7903 inputs loader")

QUINTILES = ["1", "2", "3", "4", "5", "total"]
FACTORS = {("%", "proportion"): 0.01, ("ppm", "mcg/g"): 1.0, ("g/dL", "g/L"): 10.0}
finite_values = gen.floats(min_value=-1e6, max_value=1e6, allow_nan=False)
proportions = gen.floats(min_value=0, max_value=1, allow_nan=False)
labels = gen.text(alphabet="abcdefgh_", min_size=1, max_size=8)


class SampleCopy:
    """A fresh copy of the sample inputs, for tests that Hypothesis runs many times."""

    def __enter__(self):
        self._directory = tempfile.TemporaryDirectory()
        target = pathlib.Path(self._directory.name) / "inputs"
        shutil.copytree(SAMPLE_INPUTS, target)
        return target

    def __exit__(self, *exc):
        self._directory.cleanup()


def table(values):
    return pd.DataFrame({"value": values})


@given(finite_values, gen.sampled_from(sorted(FACTORS)))
def test_known_units_convert_by_their_factor(value, units):
    given_unit, expected_unit = units
    converted = convert_units(table([value]), given_unit, expected_unit)
    assert converted["value"].tolist() == pytest.approx([value * FACTORS[units]])


@given(finite_values, gen.sampled_from(sorted(UNITS)), gen.booleans())
def test_expected_unit_passes_through(value, unit, unit_written):
    converted = convert_units(table([value]), unit if unit_written else None, unit)
    assert converted["value"].tolist() == [value]


@gen.composite
def one_dimension_mappings(draw):
    """A mapping for one dimension, the scenarios configured, and the expected rows."""
    dimension = draw(gen.sampled_from(["wealth_quintile", "sex", "scenario"]))
    scenarios = draw(gen.lists(labels, unique=True, min_size=1, max_size=4))
    keys = {
        "wealth_quintile": [1, 2, 3, 4, 5, "total"],
        "sex": ["female", "male"],
        "scenario": scenarios,
    }[dimension]
    values = draw(gen.lists(finite_values, min_size=len(keys), max_size=len(keys)))
    mapping = dict(zip(keys, values))
    expected = {str(key): value for key, value in mapping.items()}
    return dimension, mapping, scenarios, expected


@given(one_dimension_mappings())
def test_one_dimension_mapping_resolves_to_its_rows(drawn):
    dimension, mapping, scenarios, expected = drawn
    resolved = resolve_value(mapping, scenarios)
    assert set(resolved.columns) == {dimension, "value"}
    assert dict(zip(resolved[dimension], resolved["value"])) == expected


@gen.composite
def grids(draw):
    """Two dimensions with their labels, and a full table over both."""
    first = draw(gen.lists(labels, unique=True, min_size=1, max_size=3))
    second = draw(gen.lists(labels, unique=True, min_size=1, max_size=3))
    rows = list(itertools.product(first, second))
    values = draw(gen.lists(finite_values, min_size=len(rows), max_size=len(rows)))
    full = pd.DataFrame(rows, columns=["sex", "age_group"]).assign(value=values)
    narrow_values = draw(gen.lists(finite_values, min_size=len(first), max_size=len(first)))
    narrow = pd.DataFrame({"sex": first, "value": narrow_values})
    return full, narrow


@given(grids())
def test_broadcast_repeats_a_value_over_extra_dimensions(drawn):
    full, narrow = drawn
    result = broadcast({"mean": full, "sd": narrow})

    assert set(result["sd"].columns) == {"sex", "age_group", "value"}
    assert len(result["sd"]) == len(full)
    expected = dict(zip(narrow.sex, narrow.value))
    for _, row in result["sd"].iterrows():
        assert row["value"] == expected[row["sex"]]


@given(grids())
def test_broadcast_leaves_tables_with_the_same_dimensions_unchanged(drawn):
    full, _ = drawn
    result = broadcast({"mean": full, "sd": full.copy()})
    for name in ("mean", "sd"):
        actual = result[name].sort_values(["sex", "age_group"]).reset_index(drop=True)
        expected = full.sort_values(["sex", "age_group"]).reset_index(drop=True)
        pd.testing.assert_frame_equal(actual[expected.columns], expected, check_dtype=False)


@given(grids())
def test_broadcast_fails_when_shared_dimension_entries_disagree(drawn):
    full, narrow = drawn
    narrow = pd.concat([narrow, pd.DataFrame({"sex": ["unmatched_label"], "value": [1.0]})])
    with pytest.raises(ValueError, match="has sex entries"):
        broadcast({"mean": full, "sd": narrow})


@given(gen.one_of(proportions, gen.lists(proportions, min_size=6, max_size=6)))
@settings(deadline=None, max_examples=30)
def test_values_written_as_yaml_resolve_to_themselves(drawn):
    value = drawn if isinstance(drawn, float) else dict(zip([1, 2, 3, 4, 5, "total"], drawn))
    with SampleCopy() as inputs:
        path = inputs / "nigeria" / "wheat.yaml"
        document = yaml.safe_load(path.read_text())
        document["fortifiability"]["sources"]["assumed_all"]["value"] = value
        path.write_text(yaml.safe_dump(document, sort_keys=False))

        resolved = load(inputs)[("nigeria", "wheat")]["fortifiability"]

    table = resolved.parameters["value"]
    if isinstance(value, float):
        assert table["value"].tolist() == [value]
    else:
        assert dict(zip(table.wealth_quintile, table.value)) == {
            str(key): item for key, item in value.items()
        }


NEEDS = ["consumption", "u5_consumption", "fortifiability", "iron_baseline_concentration"]
FIELDS = [
    "reason",
    "decider",
    "date_of_decision",
    "compute_strategy",
    "parameters",
    "sources",
]
LOCATION = re.compile(r"^[\w./]+\.yaml:\d+: ")


@gen.composite
def breakages(draw):
    kind = draw(
        gen.sampled_from(["drop", "misspell_need", "misspell_field", "retype", "duplicate"])
    )
    return kind, draw(gen.sampled_from(NEEDS)), draw(gen.sampled_from(FIELDS))


def _break(path, kind, need, field):
    document = yaml.safe_load(path.read_text())
    if kind == "drop":
        del document[need][field]
    elif kind == "misspell_need":
        document[need + "x"] = document.pop(need)
    elif kind == "misspell_field":
        document[need][field + "x"] = document[need].pop(field)
    elif kind == "retype":
        document[need][field] = [1, 2]
    if kind != "duplicate":
        path.write_text(yaml.safe_dump(document, sort_keys=False))
    else:
        path.write_text(path.read_text() + f"\n{need}:\n  reason: again\n")


@given(breakages())
@settings(deadline=None, max_examples=40)
def test_broken_yaml_always_gives_our_error_with_file_and_line(drawn):
    kind, need, field = drawn
    with SampleCopy() as inputs:
        _break(inputs / "nigeria" / "wheat.yaml", kind, need, field)
        with pytest.raises(InputError) as error:
            load(inputs)

    problems = str(error.value).splitlines()
    assert problems
    assert all(LOCATION.match(problem) for problem in problems), problems
