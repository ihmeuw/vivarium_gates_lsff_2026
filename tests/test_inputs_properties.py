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
from lsff_utils.data_prep.inputs.resolve import _broadcast
from tests.conftest import SAMPLE_EXTRACTS, SAMPLE_INPUTS, load

finite_values = gen.floats(min_value=-1e6, max_value=1e6, allow_nan=False)
proportions = gen.floats(min_value=0, max_value=1, allow_nan=False)
labels = gen.text(alphabet="abcdefgh_", min_size=1, max_size=8)


class SampleCopy:
    """A fresh copy of the sample inputs, next to a copy of the sample extracts, for tests
    that Hypothesis runs many times."""

    def __enter__(self):
        self._directory = tempfile.TemporaryDirectory()
        target = pathlib.Path(self._directory.name) / "inputs"
        shutil.copytree(SAMPLE_INPUTS, target)
        shutil.copytree(SAMPLE_EXTRACTS, target.parent / "extracts")
        return target

    def __exit__(self, *exc):
        self._directory.cleanup()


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
    result = _broadcast({"mean": full, "sd": narrow})

    assert set(result["sd"].columns) == {"sex", "age_group", "value"}
    assert len(result["sd"]) == len(full)
    expected = dict(zip(narrow.sex, narrow.value))
    for _, row in result["sd"].iterrows():
        assert row["value"] == expected[row["sex"]]


@given(grids())
def test_broadcast_leaves_tables_with_the_same_dimensions_unchanged(drawn):
    full, _ = drawn
    result = _broadcast({"mean": full, "sd": full.copy()})
    for name in ("mean", "sd"):
        actual = result[name].sort_values(["sex", "age_group"]).reset_index(drop=True)
        expected = full.sort_values(["sex", "age_group"]).reset_index(drop=True)
        pd.testing.assert_frame_equal(actual[expected.columns], expected, check_dtype=False)


@given(grids())
def test_broadcast_fails_when_shared_dimension_entries_disagree(drawn):
    full, narrow = drawn
    narrow = pd.concat([narrow, pd.DataFrame({"sex": ["unmatched_label"], "value": [1.0]})])
    with pytest.raises(ValueError, match="has sex entries"):
        _broadcast({"mean": full, "sd": narrow})


@given(proportions)
@settings(deadline=None, max_examples=30)
def test_values_written_as_yaml_resolve_to_themselves(value):
    with SampleCopy() as inputs:
        path = inputs / "nigeria" / "wheat.yaml"
        document = yaml.safe_load(path.read_text())
        document["fortifiability"]["sources"]["assumed_all"]["value"] = value
        path.write_text(yaml.safe_dump(document, sort_keys=False))

        resolved = load(inputs)[("nigeria", "wheat")]["fortifiability"]

    assert resolved.parameters["value"].table["value"].tolist() == [value]


# Data needs that are not in a group. The group `consumption` has its own test below.
NEEDS = [
    "fortifiability",
    "iron_baseline_concentration",
    "folate_baseline_concentration",
]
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


GROUP = "consumption"
GROUP_FIELDS = ["reason", "decider", "date_of_decision", "sources", "data_needs"]
SHORT_NAMES = ["share", "mean", "sd"]
# A data need in a group can leave out a decision field, so dropping one is not a breakage
GROUP_NEED_FIELDS = ["compute_strategy", "parameters"]


@gen.composite
def group_breakages(draw):
    """A breakage of the group itself, or of one data need under its `data_needs`."""
    kinds = ["drop", "misspell_name", "misspell_field", "retype"]
    if draw(gen.booleans()):
        kind = draw(gen.sampled_from([*kinds, "duplicate"]))
        return kind, None, draw(gen.sampled_from(GROUP_FIELDS))
    kind = draw(gen.sampled_from(kinds))
    return (
        kind,
        draw(gen.sampled_from(SHORT_NAMES)),
        draw(gen.sampled_from(GROUP_NEED_FIELDS)),
    )


def _break_group(path, kind, short_name, field):
    """Break the group if `short_name` is None, and that data need of the group if not."""
    if kind == "duplicate":
        path.write_text(path.read_text() + f"\n{GROUP}:\n  reason: again\n")
        return
    document = yaml.safe_load(path.read_text())
    # The mapping that holds the name to misspell, its key there, and the broken mapping
    if short_name is None:
        parent, name = document, GROUP
    else:
        parent, name = document[GROUP]["data_needs"], short_name
    target = parent[name]
    if kind == "drop":
        del target[field]
    elif kind == "misspell_name":
        parent[name + "x"] = parent.pop(name)
    elif kind == "misspell_field":
        target[field + "x"] = target.pop(field)
    elif kind == "retype":
        target[field] = [1, 2]
    path.write_text(yaml.safe_dump(document, sort_keys=False))


@given(group_breakages())
@settings(deadline=None, max_examples=40)
def test_broken_group_always_gives_our_error_with_file_and_line(drawn):
    kind, short_name, field = drawn
    with SampleCopy() as inputs:
        _break_group(inputs / "nigeria" / "wheat.yaml", kind, short_name, field)
        with pytest.raises(InputError) as error:
            load(inputs)

    problems = str(error.value).splitlines()
    assert problems
    assert all(LOCATION.match(problem) for problem in problems), problems
