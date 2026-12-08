import pathlib
import shutil
from unittest import mock

import pytest

from lsff_utils import data_prep
from lsff_utils.data_prep import compute_strategies  # noqa: F401 (the patch replaces it)
from lsff_utils.data_prep.inputs import (
    Arm,
    DataNeedSpec,
    InputError,
    load_inputs,
    loader,
    spec,
)
from tests import sample_strategies

SAMPLE_INPUTS = pathlib.Path(__file__).parent / "fixtures" / "inputs"
NIGERIA_WHEAT = Arm("nigeria", "wheat", ("iron", "folate"), ("intervention",))


def _is_any_arm(arm):
    return True


def _is_nigeria_arm(arm):
    return arm.location == "nigeria"


def _is_no_arm(arm):
    return False


def _is_iron_arm(arm):
    return "iron" in arm.fortificants


TEST_SPEC = [
    DataNeedSpec(
        "consumption",
        "arm",
        {"share": "proportion", "mean": "g/day", "sd": "g/day"},
        frozenset({"wealth_quintile"}),
        _is_any_arm,
    ),
    DataNeedSpec(
        "u5_consumption",
        "arm",
        {"mean": "g/day", "sd": "g/day"},
        frozenset({"sex", "age_group"}),
        _is_nigeria_arm,
    ),
    DataNeedSpec(
        "fortifiability",
        "arm",
        {"value": "proportion"},
        frozenset({"wealth_quintile"}),
        _is_any_arm,
    ),
    DataNeedSpec(
        "{fortificant}_baseline_concentration",
        "arm",
        {"value": "mcg/g"},
        frozenset({"wealth_quintile"}),
        _is_any_arm,
    ),
    DataNeedSpec(
        "{fortificant}_intervention_coverage",
        "arm",
        {"value": "proportion"},
        frozenset({"scenario", "wealth_quintile"}),
        _is_no_arm,
    ),
    DataNeedSpec(
        "{vehicle}_hb_effect", "global", {"value": "g/L"}, frozenset(), _is_iron_arm
    ),
]


@pytest.fixture
def inputs_dir(tmp_path):
    """A copy of the valid sample inputs that a test may edit."""
    target = tmp_path / "inputs"
    shutil.copytree(SAMPLE_INPUTS, target)
    return target


def use_sample_strategies():
    """Make StrategyRegistry() load tests/sample_strategies.py instead of the real module."""
    return mock.patch.object(data_prep, "compute_strategies", sample_strategies)


def load(inputs_dir, arms=(NIGERIA_WHEAT,)):
    """Load inputs_dir with the test spec, the sample strategies and these arms."""
    with (
        mock.patch.object(loader, "get_configured_arms", return_value=list(arms)),
        mock.patch.object(spec, "SPEC", TEST_SPEC),
        use_sample_strategies(),
    ):
        return load_inputs(inputs_dir)


def load_error(inputs_dir, arms=(NIGERIA_WHEAT,)):
    """The InputError message from loading inputs_dir. Fails if loading succeeds."""
    with pytest.raises(InputError) as error:
        load(inputs_dir, arms)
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
