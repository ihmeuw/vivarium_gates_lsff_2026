import pathlib
import shutil

import pytest

from lsff_utils.data_prep.inputs import Arm, DataNeedSpec, InputError, load_inputs
from lsff_utils.data_prep.strategies import compute_strategy

SAMPLE_INPUTS = pathlib.Path(__file__).parent / "fixtures" / "inputs"
NIGERIA_WHEAT = Arm("nigeria", "wheat", ("iron", "folate"), ("intervention",))


def _every_arm(arm):
    return True


def _nigeria(arm):
    return arm.location == "nigeria"


def _never(arm):
    return False


def _iron(arm):
    return "iron" in arm.fortificants


TEST_SPEC = [
    DataNeedSpec(
        "consumption",
        "arm",
        {"share": "proportion", "mean": "g/day", "sd": "g/day"},
        frozenset({"wealth_quintile"}),
        _every_arm,
    ),
    DataNeedSpec(
        "u5_consumption",
        "arm",
        {"mean": "g/day", "sd": "g/day"},
        frozenset({"sex", "age_group"}),
        _nigeria,
    ),
    DataNeedSpec(
        "fortifiability",
        "arm",
        {"value": "proportion"},
        frozenset({"wealth_quintile"}),
        _every_arm,
    ),
    DataNeedSpec(
        "{fortificant}_baseline_concentration",
        "arm",
        {"value": "mcg/g"},
        frozenset({"wealth_quintile"}),
        _every_arm,
    ),
    DataNeedSpec(
        "{fortificant}_intervention_coverage",
        "arm",
        {"value": "proportion"},
        frozenset({"scenario", "wealth_quintile"}),
        _never,
    ),
    DataNeedSpec("{vehicle}_hb_effect", "global", {"value": "g/L"}, frozenset(), _iron),
]


class SampleStrategies:
    """The strategies the sample inputs use."""

    def identity(self, **values: float) -> dict[str, float]:
        """Return each parameter unchanged."""
        return dict(values)

    @compute_strategy(units={"share": "proportion", "mean": "g/day", "survey_sd": "g/day"})
    def consumer_cv(self, share: float, mean: float, survey_sd: float) -> dict[str, float]:
        """Give consumers the survey CV, then return share, mean and the SD over all women."""
        cv = survey_sd / mean
        consumer_mean = mean / share
        sd = (
            share * (cv * consumer_mean) ** 2 + share * (1 - share) * consumer_mean**2
        ) ** 0.5
        return {"share": share, "mean": mean, "sd": sd}


@pytest.fixture
def inputs_dir(tmp_path):
    """A copy of the valid sample inputs that a test may edit."""
    target = tmp_path / "inputs"
    shutil.copytree(SAMPLE_INPUTS, target)
    return target


def load(inputs_dir, arms=(NIGERIA_WHEAT,)):
    return load_inputs(inputs_dir, list(arms), spec=TEST_SPEC, strategies=SampleStrategies)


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
