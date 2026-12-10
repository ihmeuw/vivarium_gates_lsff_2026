"""Data needs: their kinds, and each form a data need takes.

A `DataNeedKind` gives the rules that a data need follows. A `DataNeed` is one data need
as written in the YAML. The resolve stage adds its parameters, ready for its compute
strategy.
"""

import dataclasses
from collections.abc import Mapping
from typing import Any, Callable

from lsff_utils.data_prep.inputs import reader
from lsff_utils.data_prep.inputs.arms import Arm
from lsff_utils.data_prep.inputs.layout import Scope
from lsff_utils.data_prep.strategies import Parameter


def _is_any_arm(arm: Arm) -> bool:
    """Every arm requires the data need."""
    return True


@dataclasses.dataclass(frozen=True, kw_only=True)
class DataNeedKind:
    """A kind of data need, before any arm fills in its name.

    Each data need in an inputs file is an example of one kind, and follows its rules.

    For example, `{fortificant}_baseline_coverage` is held in each arm file, has one
    `value` in `proportion` that does not vary by scenario, and every arm requires it. For
    an arm with folate and iron, it matches two keys: `folate_baseline_coverage` and
    `iron_baseline_coverage`.
    """

    name: str
    """The name, such as `consumption` or `{fortificant}_baseline_coverage`."""
    scope: Scope = Scope.ARM
    """Which file holds it: `arm` (`nigeria/wheat.yaml`), `location` or `global`."""
    units: dict[str, str]
    """The unit of each value by value name, such as `{"mean": "g/day", "sd": "g/day"}`."""
    varies_by_scenario: bool = False
    """Whether the values may vary by `scenario`. They may vary by any other dimension."""
    required: Callable[[Arm], bool] = _is_any_arm
    """Whether an arm requires this data need, such as only arms that fortify with iron."""

    @property
    def value_names(self) -> list[str]:
        """The names of the data need's values, such as `["mean", "sd"]`."""
        return list(self.units)


def _is_nigeria_arm(arm: Arm) -> bool:
    """Only Nigeria arms require the data need."""
    return arm.location == "nigeria"


def _is_iron_arm(arm: Arm) -> bool:
    """Only arms that fortify with iron require the data need."""
    return "iron" in arm.fortificants


DATA_NEED_KINDS: list[DataNeedKind] = [
    DataNeedKind(
        name="consumption",
        units={"share": "proportion", "mean": "g/day", "sd": "g/day"},
    ),
    DataNeedKind(
        name="u5_consumption",
        units={"mean": "g/day", "sd": "g/day"},
        required=_is_nigeria_arm,
    ),
    DataNeedKind(name="fortifiability", units={"value": "proportion"}),
    DataNeedKind(name="{fortificant}_baseline_coverage", units={"value": "proportion"}),
    DataNeedKind(name="{fortificant}_baseline_effectiveness", units={"value": "proportion"}),
    DataNeedKind(name="{fortificant}_baseline_concentration", units={"value": "mcg/g"}),
    DataNeedKind(
        name="{fortificant}_intervention_coverage",
        units={"value": "proportion"},
        varies_by_scenario=True,
    ),
    DataNeedKind(
        name="{fortificant}_intervention_effectiveness",
        units={"value": "proportion"},
        varies_by_scenario=True,
    ),
    DataNeedKind(
        name="{fortificant}_intervention_concentration",
        units={"value": "mcg/g"},
        varies_by_scenario=True,
    ),
    DataNeedKind(
        name="{vehicle}_hb_effect",
        scope=Scope.GLOBAL,
        units={"value": "g/L"},
        required=_is_iron_arm,
    ),
    DataNeedKind(
        name="bw_effect",
        scope=Scope.GLOBAL,
        units={"value": "g/(mg/person-day)"},
        required=_is_iron_arm,
    ),
]


@dataclasses.dataclass(frozen=True)
class Source:
    """One source of a data need, as written in the YAML."""

    name: str
    """The source's key under `sources`, such as `nfcms_2021`."""
    fields: Mapping[Any, Any]
    """The source's fields as loaded, such as `citation` and `value`."""
    line: int
    """The 1-based line of the source's key."""


@dataclasses.dataclass
class DataNeed:
    """One data need, as written in the YAML.

    The parse stage builds it. The resolve stage then sets its parameters, and nothing
    else changes it.
    """

    name: str
    """The data need's top-level key, such as `consumption`."""
    kind: DataNeedKind
    """The kind of data need this is an example of."""
    fields: Mapping[Any, Any]
    """The data need's fields as loaded, such as `reason` and `parameters`."""
    sources: dict[str, Source]
    """The data need's sources, by name."""
    path: str
    """The file, relative to the inputs directory."""
    line: int
    """The 1-based line of the data need's key."""
    _parameters: dict[str, Parameter] | None = dataclasses.field(
        default=None, init=False, repr=False, compare=False
    )
    """The resolved parameters, or None before the resolve stage sets them."""

    @property
    def compute_strategy(self) -> str:
        """The name of the compute strategy."""
        return str(self.fields["compute_strategy"])

    @property
    def parameter_references(self) -> dict[str, str]:
        """The source reference of each parameter, such as `nfcms_2021.mean`."""
        return {str(key): str(value) for key, value in self.fields["parameters"].items()}

    @property
    def parameters(self) -> dict[str, Parameter]:
        """Each parameter's broadcast table, and its unit from the YAML. `call` converts them.

        Raises
        ------
        RuntimeError
            If the resolve stage has not set the parameters yet.
        """
        if self._parameters is None:
            raise RuntimeError(f"data need '{self.name}' in {self.path} is not resolved yet")
        return self._parameters

    @parameters.setter
    def parameters(self, parameters: dict[str, Parameter]) -> None:
        """Set the resolved parameters. Only the resolve stage does this."""
        self._parameters = parameters

    def get_field_line(self, field: str) -> int:
        """The 1-based line of one of the data need's fields."""
        return reader.get_key_line(self.fields, field, self.line)

    def get_parameter_line(self, parameter: str) -> int:
        """The 1-based line of one parameter under `parameters`."""
        return reader.get_key_line(
            self.fields["parameters"], parameter, self.get_field_line("parameters")
        )
