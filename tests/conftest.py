import pathlib
import shutil
from unittest import mock

import pytest

from lsff_utils import data_prep
from lsff_utils.data_prep.arms import Arm
from lsff_utils.data_prep.compute import strategy_functions  # noqa: F401 (patched below)
from lsff_utils.data_prep.compute.strategies import Parameter
from lsff_utils.data_prep.inputs import (
    DataNeedGroupKind,
    DataNeedKind,
    InputError,
    input_data_need,
    load_inputs,
)
from lsff_utils.data_prep.layout import Scope
from tests import sample_strategies

SAMPLE_INPUTS = pathlib.Path(__file__).parent / "fixtures" / "inputs"
SAMPLE_EXTRACTS = pathlib.Path(__file__).parent / "fixtures" / "extracts"
NIGERIA_WHEAT = Arm("nigeria", "wheat", ("iron", "folate"), ("intervention",))
INDIA_RICE = Arm("india", "rice", ("folate",), ("intervention",))


def make_parameters(tables, units):
    """A Parameter for each table, with the unit of the same name."""
    return {name: Parameter(table, units[name]) for name, table in tables.items()}


def _is_nigeria_arm(arm):
    return arm.location == "nigeria"


def _is_no_arm(arm):
    return False


def _is_iron_arm(arm):
    return "iron" in arm.fortificants


def _is_india_rice_arm(arm):
    return (arm.location, arm.vehicle) == ("india", "rice")


CONSUMPTION = DataNeedGroupKind(name="consumption")
U5_CONSUMPTION = DataNeedGroupKind(name="u5_consumption")
PARTIAL_COVERAGE_AMOUNT = DataNeedGroupKind(name="partial_coverage_amount")
HEMOGLOBIN_PREGNANT = DataNeedGroupKind(name="hemoglobin_pregnant", scope=Scope.LOCATION)
HEMOGLOBIN_NOT_PREGNANT = DataNeedGroupKind(
    name="hemoglobin_not_pregnant", scope=Scope.LOCATION
)

TEST_KINDS = [
    DataNeedKind(short_name="share", group_kind=CONSUMPTION, unit="proportion"),
    DataNeedKind(short_name="mean", group_kind=CONSUMPTION, unit="g/day"),
    DataNeedKind(short_name="sd", group_kind=CONSUMPTION, unit="g/day"),
    DataNeedKind(
        short_name="mean",
        group_kind=U5_CONSUMPTION,
        unit="g/day",
        required=_is_nigeria_arm,
    ),
    DataNeedKind(
        short_name="sd",
        group_kind=U5_CONSUMPTION,
        unit="g/day",
        required=_is_nigeria_arm,
    ),
    DataNeedKind(short_name="fortifiability", unit="proportion"),
    DataNeedKind(short_name="{fortificant}_baseline_concentration", unit="mcg/g"),
    DataNeedKind(
        short_name="{fortificant}_intervention_coverage",
        unit="proportion",
        varies_by_scenario=True,
        required=_is_no_arm,
    ),
    DataNeedKind(
        short_name="{vehicle}_hb_effect",
        _scope=Scope.GLOBAL,
        unit="g/L",
        required=_is_iron_arm,
    ),
    DataNeedKind(
        short_name="mean",
        group_kind=PARTIAL_COVERAGE_AMOUNT,
        unit="proportion",
        required=_is_india_rice_arm,
    ),
    DataNeedKind(
        short_name="sd",
        group_kind=PARTIAL_COVERAGE_AMOUNT,
        unit="proportion",
        required=_is_india_rice_arm,
    ),
    DataNeedKind(
        short_name="wealth_quintile_probabilities",
        _scope=Scope.LOCATION,
        unit="proportion",
        required=_is_nigeria_arm,
    ),
    DataNeedKind(
        short_name="birth_weight_disparities",
        _scope=Scope.LOCATION,
        unit="g",
        required=_is_nigeria_arm,
    ),
    *[
        DataNeedKind(
            short_name=short_name, group_kind=group_kind, unit="g/L", required=_is_nigeria_arm
        )
        for group_kind in (HEMOGLOBIN_PREGNANT, HEMOGLOBIN_NOT_PREGNANT)
        for short_name in ("mean", "sd")
    ],
]


@pytest.fixture
def inputs_dir(tmp_path):
    """A copy of the valid sample inputs that a test may edit, next to a copy of the
    sample extracts in `extracts`."""
    target = tmp_path / "inputs"
    shutil.copytree(SAMPLE_INPUTS, target)
    shutil.copytree(SAMPLE_EXTRACTS, tmp_path / "extracts")
    return target


def use_sample_strategies():
    """Make StrategyRegistry() load tests/sample_strategies.py instead of the real module."""
    return mock.patch.object(data_prep.compute, "strategy_functions", sample_strategies)


def load(inputs_dir, inputs_file=NIGERIA_WHEAT.file, arms=(NIGERIA_WHEAT,)):
    """Load a file of inputs_dir with the test spec, the sample strategies and these arms.

    The extracts are the ones next to inputs_dir.
    """
    with (
        mock.patch.object(data_prep.arms, "get_configured_arms", return_value=list(arms)),
        mock.patch.object(input_data_need, "DATA_NEED_KINDS", TEST_KINDS),
        use_sample_strategies(),
    ):
        return load_inputs(inputs_dir, inputs_file, inputs_dir.parent / "extracts")


def load_error(inputs_dir, inputs_file=NIGERIA_WHEAT.file):
    """The InputError message from loading a file of inputs_dir. Fails if loading succeeds."""
    with pytest.raises(InputError) as error:
        load(inputs_dir, inputs_file)
    return str(error.value)


def edit(path, old, new):
    text = path.read_text()
    assert old in text, f"{old!r} not in {path}"
    path.write_text(text.replace(old, new, 1))


def line_of(path, text, occurrence=1):
    """The 1-based line of the given occurrence of text in path."""
    lines = [
        number for number, line in enumerate(path.read_text().splitlines(), 1) if text in line
    ]
    return lines[occurrence - 1]


def use_lookup(inputs_dir, value_fields, source="gates_foundation"):
    """Make the Nigeria wheat fortifiability use a lookup of the given source.

    The lookup's one value, `value`, has these fields, such as `metric: coverage`.
    Return the path of the arm file.
    """
    path = inputs_dir / "nigeria/wheat.yaml"
    edit(path, "    value: assumed_all", f"    value: {source}.value")
    edit(
        path,
        "    assumed_all:\n      citation: Research team assumption\n      value: 1.0\n"
        "      units: proportion\n",
        f"    {source}:\n      values:\n        value:\n"
        + "".join(f"          {line}\n" for line in value_fields),
    )
    return path
